"""Optional real-replica integration checks. Only accepts a loopback test Mongo URL.
Run: CAIXAS_TEST_MONGO_URL=mongodb://127.0.0.1:27019/?replicaSet=caixas-test python -m unittest backend.tests.test_investments_mongo
"""
import asyncio
import importlib
import os
import unittest
from uuid import uuid4
from urllib.parse import urlparse
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pymongo import AsyncMongoClient
from backend.auth import TokenData, get_current_user
from backend.investments import InvestmentService, create_investment_router

URL=os.environ.get('CAIXAS_TEST_MONGO_URL','')
@unittest.skipUnless(URL,'Requires a local test replica; never uses production credentials')
class MongoInvestmentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if urlparse(URL).hostname not in ('127.0.0.1','localhost'):
            raise RuntimeError('Integration tests only accept a loopback Mongo server.')
        self.mongo=AsyncMongoClient(URL,serverSelectionTimeoutMS=5000)
        self.db=self.mongo['caixas_integration_'+uuid4().hex]
        for name in ('transactions','investment_locks','investment_accounts','investment_movements','investment_snapshots','user_settings'):
            await self.db.create_collection(name)
        os.environ.setdefault('MONGO_URL',URL);os.environ.setdefault('DB_NAME',self.db.name)
        self.server=importlib.import_module('backend.server');self.server.db=self.db;self.server.investments=InvestmentService(self.db)
        self.user=TokenData(user_id='integration-buyer',company_id='integration-company')
        app=FastAPI();app.include_router(self.server.api_router);app.include_router(create_investment_router(self.db))
        app.dependency_overrides[get_current_user]=lambda:self.user
        self.http=AsyncClient(transport=ASGITransport(app=app),base_url='http://local-integration')
    async def asyncTearDown(self):
        await self.http.aclose();await self.mongo.drop_database(self.db.name);await self.mongo.close()
    async def account(self,balance=100000):
        r=await self.http.post('/api/investments/accounts',json=dict(name='CDB',institution='Local',box='Liberdade Financeira',opening_date='2026-10-31',opening_balance_cents=balance,request_id=uuid4().hex))
        self.assertEqual(r.status_code,201,r.text);return r.json()['id']
    def tx(self,a,request=None):
        return dict(date='2026-11-10T12:00:00Z',description='Aporte',category='Liberdade Financeira',amount=500,investment={'account_id':a,'amount_cents':50000},request_id=request or uuid4().hex)
    async def report(self):
        r=await self.http.get('/api/investments/report?start=2026-10-31&end=2026-11-30');self.assertEqual(r.status_code,200,r.text);return r.json()
    async def test_real_roundtrip_and_historical_correction(self):
        a=await self.account();r=await self.http.post('/api/transactions',json=self.tx(a));self.assertEqual(r.status_code,200,r.text)
        tx=r.json()['id']
        r=await self.http.post(f'/api/investments/accounts/{a}/withdrawals',json=dict(date='2026-11-20',amount_cents=20000,destination='box',request_id=uuid4().hex));self.assertEqual(r.status_code,201,r.text)
        r=await self.http.put(f'/api/investments/accounts/{a}/snapshots/2026-11-30',json=dict(date='2026-11-30',balance_cents=140000));self.assertEqual(r.status_code,200,r.text)
        result=await self.report();self.assertEqual(result['summary']['result_cents'],10000)
        r=await self.http.put('/api/transactions/'+tx,json={'investment':{'account_id':a,'amount_cents':40000}});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual((await self.report())['summary']['result_cents'],20000)
    async def test_concurrent_withdrawals_cannot_overdraw(self):
        a=await self.account()
        async def withdraw():return await self.http.post(f'/api/investments/accounts/{a}/withdrawals',json=dict(date='2026-11-20',amount_cents=70000,destination='box',request_id=uuid4().hex))
        results=await asyncio.gather(withdraw(),withdraw())
        self.assertEqual(sorted(r.status_code for r in results),[201,409],[r.text for r in results])
        self.assertEqual(await self.db.investment_movements.count_documents({}),1)
        self.assertEqual((await self.report())['accounts'][0]['tracked_balance_cents'],30000)
    async def test_concurrent_source_retries_only_create_one_deposit(self):
        a=await self.account();payload=self.tx(a)
        results=await asyncio.gather(*(self.http.post('/api/transactions',json=payload) for _ in range(4)))
        self.assertTrue(all(r.status_code==200 for r in results),[r.text for r in results])
        self.assertEqual(await self.db.transactions.count_documents({}),1)
        self.assertEqual(await self.db.user_settings.count_documents({}),1)
        self.assertEqual((await self.report())['accounts'][0]['deposits_cents'],50000)
    async def test_failed_source_delete_rolls_back(self):
        a=await self.account(0);r=await self.http.post('/api/transactions',json=self.tx(a));self.assertEqual(r.status_code,200,r.text)
        tx=r.json()['id']
        await self.http.post(f'/api/investments/accounts/{a}/withdrawals',json=dict(date='2026-11-20',amount_cents=40000,destination='expense',request_id=uuid4().hex))
        r=await self.http.delete('/api/transactions/'+tx);self.assertEqual(r.status_code,409,r.text)
        self.assertEqual(await self.db.transactions.count_documents({}),1)
        self.assertEqual((await self.report())['accounts'][0]['tracked_balance_cents'],10000)
