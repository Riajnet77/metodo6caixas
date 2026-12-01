"""Investment API regressions against an in-memory transactional adapter (no production data)."""
import copy
import importlib
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.auth import TokenData, get_current_user
from backend.investments import InvestmentService, cents
from backend.tests.fake_mongo import Collection, field, MISSING, matches


def match(doc, query):
    for key, value in query.items():
        if isinstance(value, dict):
            actual = field(doc, key)
            for op, compare in value.items():
                if op == '$in' and actual not in compare: return False
                if op == '$gte' and (actual is MISSING or actual < compare): return False
                if op == '$lt' and (actual is MISSING or actual >= compare): return False
                if op == '$ne' and actual == compare: return False
        elif not matches(doc, {key:value}): return False
    return True

class Cursor:
    def __init__(self, documents): self.docs=copy.deepcopy(documents)
    def sort(self, key, direction): self.docs.sort(key=lambda x:x[key],reverse=direction<0);return self
    async def to_list(self, length): return self.docs if length is None else self.docs[:length]

class FakeCollection(Collection):
    def find(self, query, projection=None, session=None): return Cursor([d for d in self.docs if match(d,query)])
    async def find_one(self, query, projection=None, session=None):
        return next((copy.deepcopy(d) for d in self.docs if match(d,query)),None)
    async def insert_one(self, doc, session=None): return await super().insert_one(doc)
    async def update_one(self, query, update, upsert=False, session=None): return await super().update_one(query,update,upsert)
    async def delete_one(self, query, session=None):
        doc=next((d for d in self.docs if match(d,query)),None)
        if doc is not None:self.docs.remove(doc)
        return SimpleNamespace(deleted_count=int(doc is not None))

class Session:
    def __init__(self, db):self.db=db
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    async def with_transaction(self, callback, **kwargs):
        snapshot={k:copy.deepcopy(c.docs) for k,c in self.db.collections.items()}
        try:return await callback(self)
        except Exception:
            for k,c in self.db.collections.items():c.docs=snapshot.get(k,[])
            raise

class DB:
    def __init__(self):self.collections={};self.client=SimpleNamespace(start_session=lambda:Session(self))
    def __getattr__(self,name):return self[name]
    def __getitem__(self,name):
        if name not in self.collections:self.collections[name]=FakeCollection()
        return self.collections[name]

class InvestmentsTests(unittest.TestCase):
    def setUp(self):
        self.db=DB();self.user=TokenData(user_id='a',company_id='one');self.number=0
        with patch.dict(os.environ,{'MONGO_URL':'mongodb://localhost:27017','DB_NAME':'test'}), patch('pymongo.AsyncMongoClient',return_value=SimpleNamespace(__getitem__=lambda _,k:self.db)):
            # server may already be imported by auth tests. Its clients are always mocked there.
            if 'backend.server' not in __import__('sys').modules:
                client=type('Client',(),{'__getitem__':lambda _,k:self.db})()
                with patch('pymongo.AsyncMongoClient',return_value=client):self.server=importlib.import_module('backend.server')
            else:self.server=importlib.import_module('backend.server')
        self.server.db=self.db;self.server.investments=InvestmentService(self.db)
        # Router factories capture their own database; isolate both routers in a test application.
        from fastapi import FastAPI
        from backend.investments import create_investment_router
        app=FastAPI();app.include_router(self.server.api_router);app.include_router(create_investment_router(self.db))
        app.dependency_overrides[get_current_user]=lambda:self.user
        self.client=TestClient(app)
    def tearDown(self):self.client.close()
    def request_id(self):self.number+=1;return f'request-{self.number:04d}'
    def account(self, balance=100000, box='Liberdade Financeira', **changes):
        data=dict(name='CDB A',institution='Banco A',box=box,opening_date='2026-10-31',opening_balance_cents=balance,request_id=self.request_id());data.update(changes)
        r=self.client.post('/api/investments/accounts',json=data);self.assertEqual(r.status_code,201,r.text);return r.json()['id']
    def tx(self,account=None,amount=500,applied=500,**changes):
        data=dict(date='2026-11-10T12:00:00Z',description='Reserva',category='Liberdade Financeira',amount=amount,request_id=self.request_id())
        if account:data['investment']={'account_id':account,'amount_cents':cents(applied)}
        data.update(changes);return self.client.post('/api/transactions',json=data)
    def withdrawal(self,a,amount=20000,destination='box',**changes):
        data=dict(date='2026-11-20',amount_cents=amount,destination=destination,request_id=self.request_id());data.update(changes)
        return self.client.post(f'/api/investments/accounts/{a}/withdrawals',json=data)
    def snapshot(self,a,balance=140000,d='2026-11-30'):
        return self.client.put(f'/api/investments/accounts/{a}/snapshots/{d}',json={'date':d,'balance_cents':balance})
    def report(self,**params):
        return self.client.get('/api/investments/report',params={'start':'2026-10-31','end':'2026-11-30',**params}).json()

    def test_profit_excludes_deposits_and_includes_withdrawals(self):
        a=self.account();self.assertEqual(self.tx(a).status_code,200);self.assertEqual(self.withdrawal(a).status_code,201);self.assertEqual(self.snapshot(a).status_code,200)
        r=self.report();row=r['accounts'][0]
        self.assertEqual(row['result_cents'],10000)
        # 100000 + 50000 * 20/30 - 20000 * 10/30 = 126666.6667
        self.assertAlmostEqual(row['return_percent'],7.894736842)
        self.assertEqual(r['summary']['result_cents'],10000)
        self.assertEqual(r['boxes'][0]['available_cents'],20000)

    def test_partial_deposit_is_single_source_and_edit_updates_ledger(self):
        a=self.account();r=self.tx(a,amount=500,applied=300);self.assertEqual(r.status_code,200);tx=r.json()['id']
        self.assertEqual(self.report()['boxes'][0]['available_cents'],20000)
        r=self.client.put('/api/transactions/'+tx,json={'investment':{'account_id':a,'amount_cents':40000}})
        self.assertEqual(r.status_code,200,r.text)
        report=self.report();self.assertEqual(len(report['accounts'][0]['events']),1);self.assertEqual(report['accounts'][0]['deposits_cents'],40000)
        self.assertEqual(self.client.delete('/api/transactions/'+tx).status_code,200)
        self.assertEqual(self.report()['accounts'][0]['deposits_cents'],0)

    def test_retries_do_not_duplicate_account_transaction_or_withdrawal(self):
        a=self.account(request_id='same-account-request');b=self.account(request_id='same-account-request');self.assertEqual(a,b)
        self.tx(a,request_id='same-deposit-request');self.tx(a,request_id='same-deposit-request')
        self.withdrawal(a,request_id='same-withdrawal-request');self.withdrawal(a,request_id='same-withdrawal-request')
        self.assertEqual(len(self.report()['accounts'][0]['events']),2)
        self.assertEqual(self.withdrawal(a,amount=10000,request_id='same-withdrawal-request').status_code,409)

    def test_missing_dates_and_zero_denominator_do_not_invent_returns(self):
        a=self.account(balance=0)
        r=self.report()['accounts'][0];self.assertIsNone(r['result_cents']);self.assertIsNone(r['return_percent'])
        self.snapshot(a,0);r=self.report()['accounts'][0];self.assertEqual(r['result_cents'],0);self.assertIsNone(r['return_percent'])

    def test_accounts_do_not_leak_across_users_or_companies(self):
        a=self.account();self.user=TokenData(user_id='b',company_id='two')
        self.assertEqual(self.report()['accounts'],[])
        self.assertEqual(self.withdrawal(a).status_code,404)
        self.assertEqual(self.snapshot(a).status_code,404)
        self.assertEqual(self.tx(a).status_code,404)
        self.user=TokenData(user_id='a',company_id='two');self.assertEqual(self.report()['accounts'],[])

    def test_reject_negative_fractional_cents_and_invalid_dates(self):
        a=self.account()
        for value in [-1,1.5,True]:self.assertEqual(self.withdrawal(a,amount=value).status_code,422)
        self.assertEqual(self.tx(a,amount=500,applied=501).status_code,422)
        self.assertEqual(self.tx(a,amount=1.001,applied=1).status_code,422)
        self.assertEqual(self.withdrawal(a,date='2099-01-01').status_code,422)
        self.assertEqual(self.snapshot(a,d='2026-10-30').status_code,409)
        self.assertEqual(self.tx(a,date='2026-10-31T12:00:00Z').status_code,409)

    def test_withdrawal_negative_and_delete_source_roll_back(self):
        a=self.account(balance=0);tx=self.tx(a).json()['id'];self.withdrawal(a,amount=40000)
        self.assertEqual(self.withdrawal(a,amount=20000).status_code,409)
        self.assertEqual(self.client.delete('/api/transactions/'+tx).status_code,409)
        self.assertEqual(len(self.report()['accounts'][0]['events']),2)

    def test_use_existing_box_reserve_and_prevent_overspending(self):
        a=self.account(balance=0);self.tx(amount=500)
        data={'date':'2026-11-15','amount_cents':30000,'request_id':self.request_id()}
        url=f'/api/investments/accounts/{a}/deposits'
        self.assertEqual(self.client.post(url,json=data).status_code,201)
        self.assertEqual(self.client.post(url,json=data).status_code,201)
        self.assertEqual(self.report()['boxes'][0]['available_cents'],20000)
        self.assertEqual(self.client.post(url,json={**data,'amount_cents':25000,'request_id':self.request_id()}).status_code,409)
        self.assertEqual(self.report()['boxes'][0]['available_cents'],20000)

    def test_snapshot_correction_recalculates_profit_and_preserves_one_point(self):
        a=self.account();self.snapshot(a,110000);self.snapshot(a,120000)
        r=self.report()['accounts'][0];self.assertEqual(r['result_cents'],20000);self.assertEqual(len(r['snapshots']),2)
        self.assertEqual(self.snapshot(a,50000).status_code,200);self.assertEqual(self.report()['accounts'][0]['result_cents'],-50000)

    def test_archive_preserves_history_and_blocks_new_deposits(self):
        a=self.account();data=dict(name='CDB antigo',institution='Banco',archived=True,opening_date='2026-10-31',opening_balance_cents=100000)
        self.assertEqual(self.client.put(f'/api/investments/accounts/{a}',json=data).status_code,200)
        self.assertEqual(len(self.report()['accounts']),1);self.assertTrue(self.report()['accounts'][0]['archived'])
        self.assertEqual(self.tx(a).status_code,409);self.assertEqual(self.withdrawal(a).status_code,409)
        self.assertEqual(self.snapshot(a).status_code,200)

    def test_portfolio_rate_is_weighted_not_mean(self):
        a=self.account(balance=10000);b=self.account(balance=90000,box='Longo Prazo')
        self.snapshot(a,20000);self.snapshot(b,90000)
        r=self.report();self.assertAlmostEqual(r['summary']['return_percent'],10)
        filtered=self.report(box='Liberdade Financeira');self.assertAlmostEqual(filtered['summary']['return_percent'],100)
        self.assertEqual(len(filtered['accounts']),1)

    def test_dashboard_separates_expenses_allocations_and_redemption_spending(self):
        a=self.account();self.tx(a);self.tx(amount=100,category='Viver');self.withdrawal(a,destination='expense')
        r=self.client.get('/api/dashboard?month=11&year=2026');self.assertEqual(r.status_code,200,r.text)
        d=r.json();self.assertEqual(d['total_allocations'],500);self.assertEqual(d['total_expenses'],300);self.assertEqual(d['withdrawal_spending'],200)
        self.assertEqual(d['balance'],-600)

    def test_reports_and_dashboard_include_more_than_1000_transactions(self):
        for i in range(1005):self.db.transactions.docs.append({'id':str(i),**{'user_id':'a','company_id':'one'},'date':'2026-11-01T12:00:00Z','description':'Reserva','category':'Longo Prazo','amount':1,'month':11,'year':2026,'created_at':datetime.now(timezone.utc).isoformat()})
        d=self.client.get('/api/dashboard?month=11&year=2026').json();self.assertEqual(d['total_allocations'],1005)
        self.assertEqual(len(self.client.get('/api/transactions?month=11&year=2026').json()),1005)

    def test_correction_of_opening_cannot_break_withdrawals(self):
        a=self.account();self.withdrawal(a,amount=90000)
        data=dict(name='A',institution='',archived=False,opening_date='2026-10-31',opening_balance_cents=10000)
        self.assertEqual(self.client.put(f'/api/investments/accounts/{a}',json=data).status_code,409)
        self.assertEqual(self.report()['accounts'][0]['opening_balance_cents'],100000)

    def test_delete_box_return_is_rejected_if_reinvested(self):
        a=self.account();w=self.withdrawal(a,amount=10000).json()['id']
        d={'date':'2026-11-21','amount_cents':10000,'request_id':self.request_id()}
        self.assertEqual(self.client.post(f'/api/investments/accounts/{a}/deposits',json=d).status_code,201)
        self.assertEqual(self.client.delete(f'/api/investments/accounts/{a}/withdrawals/{w}').status_code,409)
        self.assertEqual(len(self.report()['accounts'][0]['events']),2)

    def test_renamed_box_keeps_identity_and_linked_investment(self):
        a=self.account()
        settings=self.client.get('/api/settings?month=11&year=2026').json()
        settings['categories'][1]['name']='Minha aposentadoria'
        self.assertEqual(self.client.put('/api/settings?month=11&year=2026',json={'categories':settings['categories']}).status_code,200)
        r=self.tx(a,category='Minha aposentadoria');self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['category_key'],'financial_freedom')
        self.assertEqual(self.report()['accounts'][0]['deposits_cents'],50000)
        d=self.client.get('/api/dashboard?month=11&year=2026').json()
        self.assertEqual(d['total_allocations'],500);self.assertEqual(d['total_expenses'],0)
        self.assertEqual(d['categories_summary'][1]['actual_amount'],500)

    def test_delete_snapshot_marks_report_incomplete(self):
        a=self.account();self.snapshot(a)
        self.assertTrue(self.report()['summary']['complete'])
        self.assertEqual(self.client.delete(f'/api/investments/accounts/{a}/snapshots/2026-11-30').status_code,200)
        self.assertFalse(self.report()['summary']['complete'])

    def test_correct_deposit_recalculates_available_and_cannot_exceed_reserve(self):
        a=self.account(balance=0);self.tx(amount=500)
        payload={'date':'2026-11-15','amount_cents':30000,'request_id':self.request_id()}
        url=f'/api/investments/accounts/{a}/deposits'
        move=self.client.post(url,json=payload).json()['id']
        self.assertEqual(self.client.put(url+'/'+move,json={**payload,'amount_cents':40000}).status_code,200)
        self.assertEqual(self.report()['boxes'][0]['available_cents'],10000)
        self.assertEqual(self.client.put(url+'/'+move,json={**payload,'amount_cents':60000}).status_code,409)
        self.assertEqual(self.report()['boxes'][0]['available_cents'],10000)

if __name__=='__main__':unittest.main()
