"""Manual investment ledger. Money is stored in integer cents; snapshots are closing balances.
Linked deposits live in their source transaction, so edits/deletions cannot leave orphan deposits.
Mutations share an owner lock inside a Mongo transaction; with_transaction retries write conflicts.
"""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from backend.auth import get_current_user

BOXES = ('Liberdade Financeira', 'Longo Prazo')
CATEGORY_KEYS = ('living', 'financial_freedom', 'long_term', 'education', 'donation', 'leisure')
BOX_KEYS = {'financial_freedom': BOXES[0], 'long_term': BOXES[1]}

def box_for(transaction):
    return BOX_KEYS.get(transaction.get('category_key')) or (transaction.get('category') if transaction.get('category') in BOXES else None)
MAX_CENTS = 10**14

def today():
    return datetime.now(ZoneInfo('America/Cuiaba')).date()

def cents(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or number > Decimal(MAX_CENTS) / 100:
            raise ValueError()
        scaled = number * 100
        if scaled != scaled.to_integral_value():
            raise ValueError()
        return int(scaled)
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(422, 'Informe um valor válido com no máximo duas casas decimais.')

def owner(user):
    return {'user_id': user.user_id, 'company_id': user.company_id}

def day(value):
    return str(value)[:10]

class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

class InvestmentLink(Input):
    account_id: str = Field(min_length=1, max_length=80)
    amount_cents: StrictInt = Field(gt=0, le=MAX_CENTS)

class AccountCreate(Input):
    name: str = Field(min_length=1, max_length=100)
    institution: str = Field(default='', max_length=100)
    box: Literal['Liberdade Financeira', 'Longo Prazo']
    opening_date: date
    opening_balance_cents: StrictInt = Field(ge=0, le=MAX_CENTS)
    request_id: str = Field(min_length=8, max_length=80)

    @field_validator('opening_date')
    @classmethod
    def past_date(cls, value):
        if value > today():
            raise ValueError('A data não pode estar no futuro.')
        return value

class AccountUpdate(Input):
    name: str = Field(min_length=1, max_length=100)
    institution: str = Field(default='', max_length=100)
    archived: bool = False
    opening_date: date
    opening_balance_cents: StrictInt = Field(ge=0, le=MAX_CENTS)

class Withdrawal(Input):
    date: date
    amount_cents: StrictInt = Field(gt=0, le=MAX_CENTS)
    destination: Literal['box', 'expense']
    notes: str = Field(default='', max_length=300)
    request_id: str = Field(min_length=8, max_length=80)

class Deposit(Input):
    date: date
    amount_cents: StrictInt = Field(gt=0, le=MAX_CENTS)
    notes: str = Field(default="", max_length=300)
    request_id: str = Field(min_length=8, max_length=80)

class Snapshot(Input):
    date: date
    balance_cents: StrictInt = Field(ge=0, le=MAX_CENTS)

class InvestmentService:
    def __init__(self, db):
        self.db = db

    async def atomic(self, user, action):
        # All reads/writes in a callback use the same session. Lock serializes owner mutations.
        async with self.db.client.start_session() as session:
            async def callback(s):
                key = sha256((user.company_id + ':' + user.user_id).encode()).hexdigest()
                await self.db.investment_locks.update_one({'_id': key}, {'$inc': {'revision': 1}}, upsert=True, session=s)
                return await action(s)
            try:
                return await session.with_transaction(callback, read_concern=ReadConcern('snapshot'))
            except DuplicateKeyError:
                raise HTTPException(409, 'Outro registro foi salvo ao mesmo tempo. Atualize e tente novamente.')

    async def account(self, user, account_id, session=None):
        record = await self.db.investment_accounts.find_one({**owner(user), '_id': account_id}, session=session)
        if not record:
            raise HTTPException(404, 'Aplicação não encontrada.')
        return record

    async def records(self, collection, query, session=None):
        return await collection.find(query, session=session).to_list(None)

    async def ledger(self, user, account, session=None, override=None, remove_id=None):
        query = {**owner(user), 'investment.account_id': account['_id']}
        transactions = await self.records(self.db.transactions, query, session)
        transactions = [t for t in transactions if t['id'] != remove_id and (not override or t['id'] != override['id'])]
        if override and (override.get('investment') or {}).get('account_id') == account['_id']:
            transactions.append(override)
        events = [{'id': t['id'], 'date': day(t['date']), 'kind': 'deposit',
                   'amount_cents': t['investment']['amount_cents'], 'source': 'transaction',
                   'description': t['description']} for t in transactions]
        withdrawals = await self.records(self.db.investment_movements, {**owner(user), 'account_id': account['_id']}, session)
        events += [{**{k:v for k,v in m.items() if k not in ('_id', 'user_id', 'company_id')},
                    'id': m['_id'], 'kind': m.get('kind','withdrawal'), 'source': 'investment'} for m in withdrawals]
        snapshots = await self.records(self.db.investment_snapshots, {**owner(user), 'account_id': account['_id']}, session)
        return sorted(events, key=lambda e: (e['date'], e['id'])), sorted(snapshots, key=lambda s:s['date'])

    @staticmethod
    def validate_history(account, events, snapshots):
        # Closing snapshots override market value, never create an extra deposit.
        # Intraday ordering is unknown; deposits are available before withdrawals on the same day.
        balance = account['opening_balance_cents']
        changes = {}
        for e in events:
            changes[e['date']] = changes.get(e['date'],0) + (e['amount_cents'] if e['kind']=='deposit' else -e['amount_cents'])
        closes = {s['date']:s['balance_cents'] for s in snapshots}
        dates = sorted(set(changes) | set(closes))
        for d in dates:
            if d <= account['opening_date']:
                raise HTTPException(409, 'Movimentos e atualizações devem ocorrer após o fechamento inicial da aplicação.')
            balance += changes.get(d,0)
            if balance < 0:
                raise HTTPException(409, 'O histórico ficaria com saldo negativo. Atualize o saldo anterior ao resgate ou revise os movimentos vinculados.')
            if d in closes:
                balance = closes[d]
        return balance

    async def validate_transaction(self, user, doc, previous=None, session=None, remove=False):
        if not remove:
            if cents(doc['amount']) <= 0:
                raise HTTPException(422, 'O valor do lançamento deve ser maior que zero.')
            if date.fromisoformat(day(doc['date'])) > today():
                raise HTTPException(422, 'Não registre um lançamento efetivo em data futura.')
            link = doc.get('investment')
            if link:
                account = await self.account(user, link['account_id'], session)
                if account['archived'] and link != (previous or {}).get('investment'):
                    raise HTTPException(409, 'Reative a aplicação antes de registrar um aporte.')
                if box_for(doc) != account['box']:
                    raise HTTPException(422, 'A aplicação deve pertencer à caixa selecionada.')
                if link['amount_cents'] > cents(doc['amount']):
                    raise HTTPException(422, 'O valor aplicado não pode superar o valor destinado à caixa.')
        affected = {(d.get('investment') or {}).get('account_id') for d in [doc, previous or {}]}
        for account_id in affected - {None}:
            account = await self.account(user, account_id, session)
            events, snapshots = await self.ledger(user, account, session, override=None if remove else doc, remove_id=doc['id'])
            self.validate_history(account, events, snapshots)

    async def validate_box_cash(self, user, session=None):
        tx = await self.records(self.db.transactions, owner(user), session)
        accounts = await self.records(self.db.investment_accounts, owner(user), session)
        movements = await self.records(self.db.investment_movements, owner(user), session)
        for box in BOXES:
            ids = {a['_id'] for a in accounts if a['box']==box}
            changes = [(day(t['date']), cents(t['amount']) - (t.get('investment') or {}).get('amount_cents',0)) for t in tx if box_for(t)==box]
            changes += [(m['date'], -m['amount_cents'] if m.get('kind')=='deposit' else m['amount_cents'])
                        for m in movements if m['account_id'] in ids and (m.get('kind')=='deposit' or m.get('destination')=='box')]
            daily = {}
            for d, value in changes:
                daily[d] = daily.get(d,0) + value
            balance = 0
            for d in sorted(daily):
                balance += daily[d]
                if balance < 0:
                    raise HTTPException(409, 'Saldo disponível insuficiente na caixa nesta data. Registre a destinação da renda ou revise os movimentos anteriores.')

    async def report(self, user, start, end, box=None, session=None):
        if end < start or end > today():
            raise HTTPException(422, 'Escolha um período válido, sem data final futura.')
        query = owner(user)
        if box:
            query = {**query, 'box': box}
        accounts = await self.records(self.db.investment_accounts, query, session)
        result = []
        for account in accounts:
            events, snapshots = await self.ledger(user, account, session)
            points = [{'date': account['opening_date'], 'balance_cents': account['opening_balance_cents']}] + [
                {'date': s['date'], 'balance_cents': s['balance_cents']} for s in snapshots]
            initial = next((p for p in points if p['date']==start.isoformat()), None)
            if not initial and account['opening_date'] > start.isoformat() and account['opening_balance_cents']==0:
                initial = {'date': start.isoformat(), 'balance_cents': 0}
            final = next((p for p in points if p['date']==end.isoformat()), None)
            period = [e for e in events if start.isoformat() < e['date'] <= end.isoformat()]
            deposits = sum(e['amount_cents'] for e in period if e['kind']=='deposit')
            withdrawals = sum(e['amount_cents'] for e in period if e['kind']=='withdrawal')
            profit, rate, warning = None, None, ''
            if initial and final:
                profit = final['balance_cents'] - initial['balance_cents'] - deposits + withdrawals
                duration = (end-start).days
                if duration > 0:
                    denominator = Decimal(initial['balance_cents'])
                    for e in period:
                        weight = Decimal((end-date.fromisoformat(e['date'])).days) / Decimal(duration)
                        denominator += weight * (e['amount_cents'] if e['kind']=='deposit' else -e['amount_cents'])
                    if denominator > 0:
                        rate = float(Decimal(profit) / denominator * 100)
                    else:
                        warning = 'Rentabilidade indisponível: capital ponderado nulo ou negativo.'
                else:
                    warning = 'Escolha datas diferentes para calcular a rentabilidade.'
            else:
                warning = 'Informe saldos de fechamento nas duas datas para calcular o resultado. Não estimamos valores históricos ausentes.'
            latest = points[-1]
            remaining = [e for e in events if e['date'] > latest['date']]
            tracked = latest['balance_cents'] + sum(e['amount_cents'] if e['kind']=='deposit' else -e['amount_cents'] for e in remaining)
            result.append({**{k:v for k,v in account.items() if k not in ('_id','user_id','company_id')},
                           'id': account['_id'], 'events': events, 'snapshots': points,
                           'initial_balance_cents': initial['balance_cents'] if initial else None,
                           'final_balance_cents': final['balance_cents'] if final else None,
                           'deposits_cents': deposits, 'withdrawals_cents': withdrawals,
                           'result_cents': profit, 'return_percent': rate, 'warning': warning,
                           'latest_valuation_date': latest['date'], 'latest_valuation_cents': latest['balance_cents'],
                           'tracked_balance_cents': tracked, 'has_unvalued_movements': bool(remaining)})
        # Only aggregate accounts existing at the end; all must have matching-date valuations.
        relevant = [a for a in result if a['opening_date'] <= end.isoformat()]
        complete = bool(relevant) and all(a['result_cents'] is not None for a in relevant)
        total_initial = sum(a['initial_balance_cents'] for a in relevant) if complete else None
        total_final = sum(a['final_balance_cents'] for a in relevant) if complete else None
        total_profit = sum(a['result_cents'] for a in relevant) if complete else None
        total_rate = None
        if complete and (end-start).days > 0:
            denominator = Decimal(total_initial)
            for a in relevant:
                for e in a['events']:
                    if start.isoformat() < e['date'] <= end.isoformat():
                        denominator += Decimal((end-date.fromisoformat(e['date'])).days) / Decimal((end-start).days) * (e['amount_cents'] if e['kind']=='deposit' else -e['amount_cents'])
            if denominator > 0:
                total_rate = float(Decimal(total_profit) / denominator * 100)
        # Available money is derived from allocations and transfers, never from investment gains twice.
        tx = await self.records(self.db.transactions, owner(user), session)
        box_balances = []
        all_accounts = await self.records(self.db.investment_accounts, owner(user), session)
        all_withdrawals = await self.records(self.db.investment_movements, owner(user), session)
        for label in BOXES:
            allocated = sum(cents(t['amount']) for t in tx if box_for(t)==label)
            invested = sum((t.get('investment') or {}).get('amount_cents',0) for t in tx if box_for(t)==label)
            ids = {a['_id'] for a in all_accounts if a['box']==label}
            returned = sum(w['amount_cents'] for w in all_withdrawals if w['account_id'] in ids and w.get('destination')=='box')
            invested += sum(w['amount_cents'] for w in all_withdrawals if w['account_id'] in ids and w.get('kind')=='deposit')
            box_balances.append({'box': label, 'allocated_cents': allocated, 'deposited_cents': invested,
                                 'available_cents': allocated-invested+returned})
        return {'accounts': result, 'start': start.isoformat(), 'end': end.isoformat(), 'boxes': box_balances,
                'summary': {'complete': complete, 'initial_balance_cents': total_initial, 'final_balance_cents': total_final,
                            'result_cents': total_profit, 'return_percent': total_rate}}


def create_investment_router(db):
    router = APIRouter(prefix='/api/investments', tags=['investments'])
    service = InvestmentService(db)

    @router.get('/accounts')
    async def accounts(user=Depends(get_current_user)):
        records = await service.records(db.investment_accounts, owner(user))
        return [{**{k:v for k,v in a.items() if k not in ('_id','user_id','company_id')}, 'id': a['_id']} for a in records]

    @router.post('/accounts', status_code=201)
    async def create_account(data: AccountCreate, user=Depends(get_current_user)):
        key = sha256((user.company_id + ':' + user.user_id + ':' + data.request_id).encode()).hexdigest()
        record = {**owner(user), **data.model_dump(mode='json'), '_id': key, 'archived': False}
        async def write(s):
            existing = await db.investment_accounts.find_one({**owner(user), '_id': key}, session=s)
            if existing:
                if any(existing[k]!=record[k] for k in ('name','institution','box','opening_date','opening_balance_cents')):
                    raise HTTPException(409, 'Solicitação já utilizada com outros valores.')
                return {'id': key}
            await db.investment_accounts.insert_one(record, session=s)
            return {'id': record['_id']}
        return await service.atomic(user, write)

    @router.put('/accounts/{account_id}')
    async def update_account(account_id: str, data: AccountUpdate, user=Depends(get_current_user)):
        async def write(s):
            account = await service.account(user, account_id, s)
            if data.opening_date > today():
                raise HTTPException(422, 'O saldo inicial não pode ter data futura.')
            events, snaps = await service.ledger(user, account, s)
            update = data.model_dump(mode='json')
            service.validate_history({**account, **update}, events, snaps)
            await db.investment_accounts.update_one({**owner(user), '_id': account_id}, {'$set': update}, session=s)
            return {'status': 'saved'}
        return await service.atomic(user, write)

    @router.put('/accounts/{account_id}/snapshots/{snapshot_date}')
    async def save_snapshot(account_id: str, snapshot_date: date, data: Snapshot, user=Depends(get_current_user)):
        if snapshot_date != data.date or data.date > today():
            raise HTTPException(422, 'Data de saldo inválida.')
        async def write(s):
            account = await service.account(user, account_id, s)
            events, snaps = await service.ledger(user, account, s)
            updated = {**owner(user), 'account_id': account_id, **data.model_dump(mode='json')}
            # Opening values are immutable; use a dated adjustment on a later day.
            snaps = [p for p in snaps if p['date'] != snapshot_date.isoformat()] + [updated]
            service.validate_history(account, events, snaps)
            key = sha256((account_id + ':' + snapshot_date.isoformat()).encode()).hexdigest()
            await db.investment_snapshots.update_one({'_id': key, **owner(user)}, {'$set': updated}, upsert=True, session=s)
            return {'status': 'saved'}
        return await service.atomic(user, write)

    @router.delete('/accounts/{account_id}/snapshots/{snapshot_date}')
    async def delete_snapshot(account_id: str, snapshot_date: date, user=Depends(get_current_user)):
        async def write(s):
            account = await service.account(user, account_id, s)
            events, snaps = await service.ledger(user, account, s)
            if snapshot_date.isoformat() == account['opening_date']:
                raise HTTPException(409, 'Corrija o saldo inicial em Editar aplicação.')
            service.validate_history(account, events, [p for p in snaps if p['date'] != snapshot_date.isoformat()])
            result = await db.investment_snapshots.delete_one({**owner(user), 'account_id': account_id, 'date': snapshot_date.isoformat()}, session=s)
            if not result.deleted_count:
                raise HTTPException(404, 'Saldo não encontrado.')
            return {'status': 'deleted'}
        return await service.atomic(user, write)

    @router.post('/accounts/{account_id}/withdrawals', status_code=201)
    async def withdraw(account_id: str, data: Withdrawal, user=Depends(get_current_user)):
        if data.date > today():
            raise HTTPException(422, 'Não registre um resgate em data futura.')
        async def write(s):
            account = await service.account(user, account_id, s)
            if account['archived']:
                raise HTTPException(409, 'Reative a aplicação para registrar um resgate.')
            key = sha256((account_id + ':' + data.request_id).encode()).hexdigest()
            record = {**owner(user), **data.model_dump(mode='json'), 'account_id': account_id, '_id': key, 'kind': 'withdrawal'}
            existing = await db.investment_movements.find_one({'_id': key, **owner(user)}, session=s)
            if existing:
                if any(existing[k] != record[k] for k in ('date','amount_cents','destination','notes')):
                    raise HTTPException(409, 'Esta solicitação já foi utilizada com outros valores.')
                return {'id': key}
            events, snapshots = await service.ledger(user, account, s)
            service.validate_history(account, events + [{**record, 'kind': 'withdrawal'}], snapshots)
            await db.investment_movements.insert_one(record, session=s)
            await service.validate_box_cash(user, s)
            return {'id': key}
        return await service.atomic(user, write)

    @router.put('/accounts/{account_id}/withdrawals/{movement_id}')
    async def correct_withdrawal(account_id: str, movement_id: str, data: Withdrawal, user=Depends(get_current_user)):
        if data.date > today():
            raise HTTPException(422, 'Não registre um resgate em data futura.')
        async def write(s):
            account = await service.account(user, account_id, s)
            existing = await db.investment_movements.find_one({**owner(user), '_id': movement_id, 'account_id': account_id, 'kind': 'withdrawal'}, session=s)
            if not existing:
                raise HTTPException(404, 'Resgate não encontrado.')
            events, snaps = await service.ledger(user, account, s)
            replacement = {**data.model_dump(mode='json'), 'kind': 'withdrawal'}
            service.validate_history(account, [e for e in events if e['id']!=movement_id]+[replacement], snaps)
            await db.investment_movements.update_one({**owner(user), '_id': movement_id}, {'$set': {k:v for k,v in data.model_dump(mode='json').items() if k!='request_id'}}, session=s)
            await service.validate_box_cash(user, s)
            return {'status': 'saved'}
        return await service.atomic(user, write)

    @router.delete('/accounts/{account_id}/withdrawals/{movement_id}')
    async def delete_withdrawal(account_id: str, movement_id: str, user=Depends(get_current_user)):
        async def write(s):
            await service.account(user, account_id, s)
            result = await db.investment_movements.delete_one({**owner(user), '_id': movement_id, 'account_id': account_id, 'kind': 'withdrawal'}, session=s)
            if not result.deleted_count:
                raise HTTPException(404, 'Resgate não encontrado.')
            await service.validate_box_cash(user, s)
            return {'status': 'deleted'}
        return await service.atomic(user, write)

    @router.post('/accounts/{account_id}/deposits', status_code=201)
    async def deposit(account_id: str, data: Deposit, user=Depends(get_current_user)):
        if data.date > today():
            raise HTTPException(422, 'Não registre um aporte em data futura.')
        async def write(s):
            account = await service.account(user, account_id, s)
            if account['archived']:
                raise HTTPException(409, 'Reative a aplicação antes de registrar um aporte.')
            key = sha256((account_id + ':deposit:' + data.request_id).encode()).hexdigest()
            record = {**owner(user), **data.model_dump(mode='json'), 'account_id': account_id, '_id': key, 'kind': 'deposit'}
            existing = await db.investment_movements.find_one({'_id': key, **owner(user)}, session=s)
            if existing:
                if any(existing[k]!=record[k] for k in ('date','amount_cents','notes')):
                    raise HTTPException(409, 'Solicitação já utilizada com outros valores.')
                return {'id': key}
            events, snapshots = await service.ledger(user, account, s)
            service.validate_history(account, events + [record], snapshots)
            await db.investment_movements.insert_one(record, session=s)
            await service.validate_box_cash(user, s)
            return {'id': key}
        return await service.atomic(user, write)

    @router.put('/accounts/{account_id}/deposits/{movement_id}')
    async def correct_deposit(account_id: str, movement_id: str, data: Deposit, user=Depends(get_current_user)):
        if data.date > today():
            raise HTTPException(422, 'Não registre um aporte em data futura.')
        async def write(s):
            account = await service.account(user, account_id, s)
            existing = await db.investment_movements.find_one({**owner(user), '_id': movement_id, 'account_id': account_id, 'kind': 'deposit'}, session=s)
            if not existing:
                raise HTTPException(404, 'Aporte não encontrado.')
            events, snaps = await service.ledger(user, account, s)
            replacement = {**data.model_dump(mode='json'), 'kind': 'deposit'}
            service.validate_history(account, [e for e in events if e['id']!=movement_id]+[replacement], snaps)
            await db.investment_movements.update_one({**owner(user), '_id': movement_id}, {'$set': {k:v for k,v in data.model_dump(mode='json').items() if k!='request_id'}}, session=s)
            await service.validate_box_cash(user, s)
            return {'status': 'saved'}
        return await service.atomic(user, write)

    @router.delete('/accounts/{account_id}/deposits/{movement_id}')
    async def delete_deposit(account_id: str, movement_id: str, user=Depends(get_current_user)):
        async def write(s):
            account = await service.account(user, account_id, s)
            events, snapshots = await service.ledger(user, account, s)
            service.validate_history(account, [e for e in events if e['id']!=movement_id], snapshots)
            result = await db.investment_movements.delete_one({**owner(user), '_id': movement_id, 'account_id': account_id, 'kind': 'deposit'}, session=s)
            if not result.deleted_count:
                raise HTTPException(404, 'Aporte não encontrado.')
            await service.validate_box_cash(user, s)
            return {'status': 'deleted'}
        return await service.atomic(user, write)

    @router.get('/report')
    async def report(start: date, end: date, box: Literal['Liberdade Financeira','Longo Prazo'] | None = Query(default=None), user=Depends(get_current_user)):
        async with db.client.start_session() as session:
            async def read(s):
                return await service.report(user, start, end, box, s)
            return await session.with_transaction(read, read_concern=ReadConcern('snapshot'))

    return router
