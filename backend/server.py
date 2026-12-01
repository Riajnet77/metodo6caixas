# FORCAR_NOVA_LEITURA
from fastapi import FastAPI, APIRouter, HTTPException, Depends, Query
from fastapi.security import OAuth2PasswordRequestForm
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError
from starlette.responses import JSONResponse
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, EmailStr, model_validator
from typing import List, Optional, Dict
import uuid
from datetime import datetime, timezone, timedelta
from collections import defaultdict

# Import authentication functions
from backend.auth import (
    Token, TokenData, User, UserInDB, UserCreate, UserLogin,
    verify_password, get_password_hash, create_access_token, get_current_user, configure_auth
)

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncMongoClient(mongo_url)
db = client[os.environ['DB_NAME']]
configure_auth(db)
from backend.customer_access import create_customer_router, find_email_user, ensure_account_access
from backend.investments import InvestmentLink, InvestmentService, BOXES, CATEGORY_KEYS, box_for, cents, create_investment_router
investments = InvestmentService(db)

# Create the main app without a prefix
app = FastAPI(
    docs_url=None,      # Desabilita /docs em produção
    redoc_url=None,     # Desabilita /redoc em produção
    openapi_url=None,   # Desabilita /openapi.json em produção
)

# Rate limiting por IP
from collections import defaultdict
import time

from threading import Lock

rate_limit_store = defaultdict(list)
rate_limit_lock = Lock()

def check_rate_limit(ip: str, max_requests: int = 5, window: int = 60) -> bool:
    now = time.time()
    with rate_limit_lock:
        rate_limit_store[ip] = [r for r in rate_limit_store[ip] if now - r < window]
        if len(rate_limit_store[ip]) >= max_requests:
            return False
        rate_limit_store[ip].append(now)
        return True

# Create routers
api_router = APIRouter(prefix="/api")
auth_router = APIRouter(prefix="/api/auth", tags=["authentication"])

# Default categories with ideal percentages
DEFAULT_CATEGORIES = [
    {"name": "Viver", "ideal_percentage": 50, "description": "Moradia, alimentação, transporte"},
    {"name": "Liberdade Financeira", "ideal_percentage": 10, "description": "Investimentos"},
    {"name": "Longo Prazo", "ideal_percentage": 10, "description": "Poupança para sonhos grandes"},
    {"name": "Educação", "ideal_percentage": 10, "description": "Cursos, livros, desenvolvimento"},
    {"name": "Doação", "ideal_percentage": 10, "description": "Dízimo, ofertas, projetos sociais"},
    {"name": "Lazer", "ideal_percentage": 10, "description": "Entretenimento, viagens"}
]

for i, category in enumerate(DEFAULT_CATEGORIES):
    category['key'] = CATEGORY_KEYS[i]

# ==================== MODELS ====================

class Category(BaseModel):
    key: str = ""
    name: str
    ideal_percentage: float
    description: str = ""

class UserSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    company_id: str
    month: int  # Mês da configuração
    year: int   # Ano da configuração
    monthly_income: float  # Renda mensal fixa
    extra_income: float = 0.0  # Renda extra do mês
    total_income: float  # Renda total (calculado automaticamente)
    categories: List[Category] = Field(default_factory=lambda: [Category(**cat) for cat in DEFAULT_CATEGORIES])
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class UserSettingsCreate(BaseModel):
    month: int
    year: int
    monthly_income: float
    extra_income: float = 0.0
    categories: Optional[List[Category]] = None

class UserSettingsUpdate(BaseModel):
    monthly_income: Optional[float] = None
    extra_income: Optional[float] = None
    categories: Optional[List[Category]] = None

class Transaction(BaseModel):
    category_key: Optional[str] = None
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    company_id: str
    date: datetime
    description: str
    category: str
    amount: float
    investment: Optional[InvestmentLink] = None
    month: int
    year: int
    notes: Optional[str] = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class TransactionCreate(BaseModel):
    request_id: Optional[str] = Field(default=None, min_length=8, max_length=80)
    date: datetime
    description: str
    category: str
    amount: float
    investment: Optional[InvestmentLink] = None
    notes: Optional[str] = ""

class TransactionUpdate(BaseModel):
    @model_validator(mode='before')
    @classmethod
    def required_values(cls, values):
        if any(k in values and values[k] is None for k in ('date','description','category','amount')):
            raise ValueError('Os campos do lançamento não podem ser nulos.')
        return values
    date: Optional[datetime] = None
    description: Optional[str] = None
    category: Optional[str] = None
    amount: Optional[float] = None
    investment: Optional[InvestmentLink] = None
    notes: Optional[str] = None

class Goal(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    company_id: str
    name: str
    category: str
    target_amount: float
    deadline: Optional[datetime] = None
    current_amount: float = 0.0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class GoalCreate(BaseModel):
    name: str
    category: str
    target_amount: float
    deadline: Optional[datetime] = None

class GoalUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    target_amount: Optional[float] = None
    deadline: Optional[datetime] = None
    current_amount: Optional[float] = None

class CategorySummary(BaseModel):
    name: str
    ideal_amount: float
    ideal_percentage: float
    actual_amount: float
    actual_percentage: float
    execution_percentage: float  # Novo: (Real / Ideal) × 100
    status: str

class DashboardData(BaseModel):
    monthly_income: float
    extra_income: float
    total_income: float
    total_expenses: float
    total_allocations: float = 0
    withdrawal_spending: float = 0
    balance: float
    categories_summary: List[CategorySummary]
    month: int
    year: int

# ==================== HELPER FUNCTIONS ====================

def calculate_status(execution_percentage: float) -> str:
    """
    Calculate status based on execution percentage
    < 100%: ok (gastou menos - BOM)
    = 100%: warning (gastou exatamente - OK)
    > 100%: critical (gastou mais - RUIM)
    """
    if execution_percentage < 100:
        return "ok"  # Verde - gastou menos que o ideal
    elif execution_percentage == 100:
        return "perfect"  # Azul - gastou exatamente o ideal
    else:
        return "critical"  # Vermelho - gastou mais que o ideal

async def get_or_create_settings(user_id: str, company_id: str, month: int, year: int, session=None) -> UserSettings:
    """Get existing settings for specific month or create default ones"""
    settings_doc = await db.user_settings.find_one(
        {"user_id": user_id, "company_id": company_id, "month": month, "year": year}, 
        {"_id": 0}, session=session
    )
    
    if settings_doc:
        if isinstance(settings_doc.get('created_at'), str):
            settings_doc['created_at'] = datetime.fromisoformat(settings_doc['created_at'])
        if isinstance(settings_doc.get('updated_at'), str):
            settings_doc['updated_at'] = datetime.fromisoformat(settings_doc['updated_at'])
        for i, category in enumerate(settings_doc.get('categories', [])):
            if i < len(CATEGORY_KEYS):
                category.setdefault('key', CATEGORY_KEYS[i])
                if not category['key']: category['key'] = CATEGORY_KEYS[i]
        return UserSettings(**settings_doc)
    
    # Create default settings for this month
    default_settings = UserSettings(
    user_id=user_id,
    company_id=company_id,
    month=month,
    year=year,
    monthly_income=0.0,
    extra_income=0.0,
    total_income=0.0
)
    doc = default_settings.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    doc['updated_at'] = doc['updated_at'].isoformat()
    await db.user_settings.insert_one(doc, session=session)
    return default_settings

# ==================== AUTHENTICATION ROUTES ====================

@auth_router.post("/register", response_model=Token)
async def register(user_data: UserCreate):
    raise HTTPException(403, "O cadastro é liberado após a confirmação da compra. Use o link enviado ao email do comprador.")

@auth_router.post("/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    """Login user"""
    # Find user
    user_doc = await find_email_user(db, form_data.username)
    if not user_doc:
        raise HTTPException(
            status_code=401,
            detail="Email ou senha incorretos"
        )
    
    # Convert dates
    if isinstance(user_doc.get('created_at'), str):
        user_doc['created_at'] = datetime.fromisoformat(user_doc['created_at'])
    
    user = UserInDB(**user_doc)
    
    # Verify password
    if not user_doc.get("has_password", True) or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=401,
            detail="Email ou senha incorretos"
        )
    
    await ensure_account_access(db, user_doc)

    # Create access token
    access_token = create_access_token(
        data={
            "sub": user.id,
            "email": user.email,
            "company_id": user.company_id,
            "ver": user_doc.get("auth_version", 0)
        }
    )
    
    return Token(access_token=access_token, token_type="bearer")

@auth_router.get("/me", response_model=User)
async def get_me(current_user: TokenData = Depends(get_current_user)):
    """Get current user info"""
    user_doc = await db.users.find_one({"id": current_user.user_id}, {"_id": 0, "hashed_password": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    if isinstance(user_doc.get('created_at'), str):
        user_doc['created_at'] = datetime.fromisoformat(user_doc['created_at'])
    
    return User(**user_doc)

# ==================== PROTECTED ROUTES ====================

@api_router.get("/")
async def root():
    return {"message": "O Hábito da Economia e Gestão Financeira API"}

# Settings Routes
@api_router.get("/settings", response_model=UserSettings)
async def get_settings(
    month: Optional[int] = Query(default=None, ge=1, le=12),
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    current_user: TokenData = Depends(get_current_user)
):
    now = datetime.now()
    target_month = month if month is not None else now.month
    target_year = year if year is not None else now.year
    return await get_or_create_settings(current_user.user_id, current_user.company_id, target_month, target_year)

@api_router.put("/settings", response_model=UserSettings)
async def update_settings(
    input: UserSettingsUpdate,
    month: Optional[int] = Query(default=None, ge=1, le=12),
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    current_user: TokenData = Depends(get_current_user)
):
    now = datetime.now()
    target_month = month if month is not None else now.month
    target_year = year if year is not None else now.year
    
    settings = await get_or_create_settings(current_user.user_id, current_user.company_id, target_month, target_year)
    
    if input.monthly_income is not None:
        settings.monthly_income = input.monthly_income
    if input.extra_income is not None:
        settings.extra_income = input.extra_income
    if input.categories is not None:
        if len(input.categories) != len(settings.categories):
            raise HTTPException(422, 'Mantenha as seis caixas do método.')
        for i, category in enumerate(input.categories):
            expected = settings.categories[i].key
            if category.key and category.key != expected:
                raise HTTPException(422, 'A identificação da caixa não pode ser alterada.')
            category.key = expected
        settings.categories = input.categories
    
    # Recalcular total_income
    settings.total_income = settings.monthly_income + settings.extra_income
    settings.updated_at = datetime.now(timezone.utc)
    
    doc = settings.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    doc['updated_at'] = doc['updated_at'].isoformat()
    
    await db.user_settings.update_one(
        {"user_id": current_user.user_id, "company_id": current_user.company_id, "month": target_month, "year": target_year},
        {"$set": doc},
        upsert=True
    )
    
    return settings

# Transaction Routes
@api_router.get("/transactions", response_model=List[Transaction])
async def get_transactions(
    month: Optional[int] = Query(default=None, ge=1, le=12),
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    category: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user)
):
    query = {"user_id": current_user.user_id, "company_id": current_user.company_id}
    
    if month is not None:
        query["month"] = month
    if year is not None:
        query["year"] = year
    if category is not None:
        query["category"] = category
    
    transactions = await db.transactions.find(query, {"_id": 0}).sort("date", -1).to_list(None)
    
    for trans in transactions:
        if isinstance(trans.get('date'), str):
            trans['date'] = datetime.fromisoformat(trans['date'])
        if isinstance(trans.get('created_at'), str):
            trans['created_at'] = datetime.fromisoformat(trans['created_at'])
    
    return transactions

@api_router.post("/transactions", response_model=Transaction)
async def create_transaction(
    input: TransactionCreate,
    current_user: TokenData = Depends(get_current_user)
):
    transaction = Transaction(
        user_id=current_user.user_id,
        company_id=current_user.company_id,
        date=input.date,
        description=input.description,
        category=input.category,
        amount=input.amount,
        notes=input.notes,
        investment=input.investment,
        month=input.date.month,
        year=input.date.year
    )
    
    doc = transaction.model_dump()
    doc['date'] = doc['date'].isoformat()
    doc['created_at'] = doc['created_at'].isoformat()
    
    async def write(session):
        settings = await get_or_create_settings(current_user.user_id, current_user.company_id, transaction.month, transaction.year, session=session)
        transaction.category_key = next((c.key for c in settings.categories if c.name == transaction.category), None)
        doc['category_key'] = transaction.category_key
        if input.request_id:
            from hashlib import sha256
            doc['id'] = sha256((current_user.company_id + ':' + current_user.user_id + ':' + input.request_id).encode()).hexdigest()
            transaction.id = doc['id']
            existing = await db.transactions.find_one({'id': doc['id'], 'user_id': current_user.user_id, 'company_id': current_user.company_id}, session=session)
            if existing:
                if any(existing.get(k)!=doc.get(k) for k in ('date','description','category','amount','notes','investment')):
                    raise HTTPException(409, 'Solicitação já utilizada com outros valores.')
                return Transaction(**existing)
        await investments.validate_transaction(current_user, doc, session=session)
        await db.transactions.insert_one({**doc, '_id': doc['id']}, session=session)
        await investments.validate_box_cash(current_user, session)
        return transaction
    return await investments.atomic(current_user, write)

@api_router.put("/transactions/{transaction_id}", response_model=Transaction)
async def update_transaction(
    transaction_id: str,
    input: TransactionUpdate,
    current_user: TokenData = Depends(get_current_user)
):
    async def write(session):
        query = {"id": transaction_id, "user_id": current_user.user_id, "company_id": current_user.company_id}
        existing = await db.transactions.find_one(query, {"_id": 0}, session=session)
        if not existing:
            raise HTTPException(404, "Transação não encontrada")
        updated = Transaction(**{**existing, **input.model_dump(exclude_unset=True)})
        updated.month, updated.year = updated.date.month, updated.date.year
        if input.category is not None:
            settings = await get_or_create_settings(current_user.user_id, current_user.company_id, updated.month, updated.year, session=session)
            updated.category_key = next((c.key for c in settings.categories if c.name == updated.category), None)
        doc = updated.model_dump(mode='json')
        await investments.validate_transaction(current_user, doc, previous=existing, session=session)
        await db.transactions.update_one(query, {"$set": doc}, session=session)
        await investments.validate_box_cash(current_user, session)
        return updated
    return await investments.atomic(current_user, write)

@api_router.delete("/transactions/{transaction_id}")
async def delete_transaction(
    transaction_id: str,
    current_user: TokenData = Depends(get_current_user)
):
    async def write(session):
        query = {"id": transaction_id, "user_id": current_user.user_id, "company_id": current_user.company_id}
        existing = await db.transactions.find_one(query, session=session)
        if not existing:
            raise HTTPException(404, "Transação não encontrada")
        await investments.validate_transaction(current_user, existing, session=session, remove=True)
        await db.transactions.delete_one(query, session=session)
        await investments.validate_box_cash(current_user, session)
        return {"message": "Transação excluída com sucesso"}
    return await investments.atomic(current_user, write)

# Goal Routes
@api_router.get("/goals", response_model=List[Goal])
async def get_goals(current_user: TokenData = Depends(get_current_user)):
    goals = await db.goals.find({
        "user_id": current_user.user_id,
        "company_id": current_user.company_id
    }, {"_id": 0}).to_list(100)
    
    for goal in goals:
        if isinstance(goal.get('deadline'), str) and goal.get('deadline'):
            goal['deadline'] = datetime.fromisoformat(goal['deadline'])
        if isinstance(goal.get('created_at'), str):
            goal['created_at'] = datetime.fromisoformat(goal['created_at'])
    
    return goals

@api_router.post("/goals", response_model=Goal)
async def create_goal(
    input: GoalCreate,
    current_user: TokenData = Depends(get_current_user)
):
    goal = Goal(
        user_id=current_user.user_id,
        company_id=current_user.company_id,
        name=input.name,
        category=input.category,
        target_amount=input.target_amount,
        deadline=input.deadline
    )
    
    doc = goal.model_dump()
    if doc.get('deadline'):
        doc['deadline'] = doc['deadline'].isoformat()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.goals.insert_one(doc)
    return goal

@api_router.put("/goals/{goal_id}", response_model=Goal)
async def update_goal(
    goal_id: str,
    input: GoalUpdate,
    current_user: TokenData = Depends(get_current_user)
):
    existing_doc = await db.goals.find_one({
        "id": goal_id,
        "user_id": current_user.user_id,
        "company_id": current_user.company_id
    }, {"_id": 0})
    
    if not existing_doc:
        raise HTTPException(status_code=404, detail="Meta não encontrada")
    
    if isinstance(existing_doc.get('deadline'), str) and existing_doc.get('deadline'):
        existing_doc['deadline'] = datetime.fromisoformat(existing_doc['deadline'])
    if isinstance(existing_doc.get('created_at'), str):
        existing_doc['created_at'] = datetime.fromisoformat(existing_doc['created_at'])
    
    goal = Goal(**existing_doc)
    
    if input.name is not None:
        goal.name = input.name
    if input.category is not None:
        goal.category = input.category
    if input.target_amount is not None:
        goal.target_amount = input.target_amount
    if input.deadline is not None:
        goal.deadline = input.deadline
    if input.current_amount is not None:
        goal.current_amount = input.current_amount
    
    doc = goal.model_dump()
    if doc.get('deadline'):
        doc['deadline'] = doc['deadline'].isoformat()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.goals.update_one(
        {"id": goal_id, "company_id": current_user.company_id},
        {"$set": doc}
    )
    
    return goal

@api_router.delete("/goals/{goal_id}")
async def delete_goal(
    goal_id: str,
    current_user: TokenData = Depends(get_current_user)
):
    result = await db.goals.delete_one({
        "id": goal_id,
        "user_id": current_user.user_id,
        "company_id": current_user.company_id
    })
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Meta não encontrada")
    return {"message": "Meta excluída com sucesso"}

# Dashboard Route
@api_router.get("/dashboard", response_model=DashboardData)
async def get_dashboard(
    month: Optional[int] = Query(default=None, ge=1, le=12),
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    current_user: TokenData = Depends(get_current_user)
):
    now = datetime.now()
    target_month = month if month is not None else now.month
    target_year = year if year is not None else now.year
    
    settings = await get_or_create_settings(current_user.user_id, current_user.company_id, target_month, target_year)
    
    transactions = await db.transactions.find({
        "user_id": current_user.user_id,
        "company_id": current_user.company_id,
        "month": target_month,
        "year": target_year
    }, {"_id": 0}).to_list(None)
    
    category_totals = defaultdict(float)
    total_expenses_cents = 0
    total_allocations_cents = 0
    
    for trans in transactions:
        value = cents(trans['amount'])
        key = trans.get('category_key') or next((c.key for c in settings.categories if c.name==trans['category']), trans['category'])
        category_totals[key] += value
        if box_for(trans) or key in ('financial_freedom', 'long_term'):
            total_allocations_cents += value
        else:
            total_expenses_cents += value
    
    categories_summary = []
    for cat in settings.categories:
        actual_amount = category_totals.get(cat.key, 0) / 100
        ideal_amount = settings.total_income * (cat.ideal_percentage / 100)
        actual_percentage = (actual_amount / settings.total_income * 100) if settings.total_income > 0 else 0
        
        # Novo cálculo: Executado % = (Real / Ideal) × 100
        if ideal_amount > 0:
            execution_percentage = (actual_amount / ideal_amount) * 100
        else:
            execution_percentage = 0.0
        
        status = calculate_status(execution_percentage)
        
        categories_summary.append(CategorySummary(
            name=cat.name,
            ideal_amount=ideal_amount,
            ideal_percentage=cat.ideal_percentage,
            actual_amount=actual_amount,
            actual_percentage=actual_percentage,
            execution_percentage=execution_percentage,
            status=status
        ))
    
    withdrawals = await db.investment_movements.find({
        "user_id": current_user.user_id, "company_id": current_user.company_id,
        "destination": "expense", "date": {"$gte": f"{target_year:04d}-{target_month:02d}-01", "$lt": f"{target_year+1:04d}-01-01" if target_month==12 else f"{target_year:04d}-{target_month+1:02d}-01"}
    }).to_list(None)
    withdrawal_spending = sum(w['amount_cents'] for w in withdrawals) / 100
    total_expenses = total_expenses_cents / 100 + withdrawal_spending
    total_allocations = total_allocations_cents / 100
    # Spending funded by a redemption is already covered by prior savings, not current income.
    balance = settings.total_income - total_expenses - total_allocations + withdrawal_spending
    
    return DashboardData(
        monthly_income=settings.monthly_income,
        extra_income=settings.extra_income,
        total_income=settings.total_income,
        total_expenses=total_expenses,
        total_allocations=total_allocations,
        withdrawal_spending=withdrawal_spending,
        balance=balance,
        categories_summary=categories_summary,
        month=target_month,
        year=target_year
    )

# Example data route (public - no authentication required)
@api_router.get("/examples/{profile_type}")
async def get_example_data(profile_type: str):
    """Get example data for 'iniciante' or 'veterano' profiles"""
    
    if profile_type == "iniciante":
        return {
            "profile": "Iniciante",
            "monthly_income": 5000.0,
            "transactions": [
                {"description": "Aluguel", "category": "Viver", "amount": 1500},
                {"description": "Mercado", "category": "Viver", "amount": 800},
                {"description": "Transporte", "category": "Viver", "amount": 400},
                {"description": "Conta de luz", "category": "Viver", "amount": 200},
                {"description": "Internet", "category": "Viver", "amount": 100},
                {"description": "Restaurantes", "category": "Viver", "amount": 500},
                {"description": "Netflix", "category": "Lazer", "amount": 50},
                {"description": "Cinema", "category": "Lazer", "amount": 150},
                {"description": "Roupas", "category": "Lazer", "amount": 300},
                {"description": "Compras impulsivas", "category": "Lazer", "amount": 400}
            ],
            "description": "Sem controle, gastando demais em supérfluos"
        }
    elif profile_type == "veterano":
        return {
            "profile": "Veterano",
            "monthly_income": 5000.0,
            "transactions": [
                {"description": "Aluguel", "category": "Viver", "amount": 1500},
                {"description": "Mercado", "category": "Viver", "amount": 600},
                {"description": "Transporte", "category": "Viver", "amount": 300},
                {"description": "Contas", "category": "Viver", "amount": 200},
                {"description": "Investimentos", "category": "Liberdade Financeira", "amount": 500},
                {"description": "Poupança", "category": "Longo Prazo", "amount": 500},
                {"description": "Curso online", "category": "Educação", "amount": 300},
                {"description": "Livros", "category": "Educação", "amount": 100},
                {"description": "Dízimo", "category": "Doação", "amount": 500},
                {"description": "Cinema", "category": "Lazer", "amount": 100},
                {"description": "Streaming", "category": "Lazer", "amount": 50}
            ],
            "description": "Controle total, equilibrando todas as áreas"
        }
    else:
        raise HTTPException(status_code=404, detail="Profile type not found. Use 'iniciante' or 'veterano'")

# Include routers
from backend.onboarding import create_onboarding_router
app.include_router(create_onboarding_router(db))
app.include_router(create_investment_router(db))
app.include_router(create_customer_router(db))
app.include_router(auth_router)
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Rate limiting nas rotas de auth
        if request.url.path in ["/api/auth/login", "/api/auth/register", "/api/auth/forgot-password", "/api/auth/reset-password"]:
            # Uvicorn resolves client addresses from trusted proxies; do not trust
            # a forwarded header supplied directly by an arbitrary caller.
            ip = request.client.host if request.client else "unknown"
            if not check_rate_limit(ip, max_requests=5, window=60):
                origin = request.headers.get("origin", "*")
                return Response(
                    content='{"detail": "Muitas tentativas. Aguarde 1 minuto e tente novamente."}',
                    status_code=429,
                    media_type="application/json",
                    headers={
                        "Access-Control-Allow-Origin": origin,
                        "Access-Control-Allow-Credentials": "true",
                        "Access-Control-Allow-Methods": "*",
                        "Access-Control-Allow-Headers": "*",
        }
    )

        response = await call_next(request)

        # Headers de segurança
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Cache-Control"] = "no-store"

        return response

app.add_middleware(SecurityHeadersMiddleware)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    await client.close()


@app.on_event("startup")
async def create_recovery_expiry_index():
    try:
        for name in ('investment_accounts', 'investment_movements', 'investment_snapshots'):
            await db[name].create_index([('user_id', 1), ('company_id', 1)])
        await db.transactions.create_index([('user_id', 1), ('company_id', 1), ('investment.account_id', 1)])
        await db.password_reset_tokens.create_index("expires_at", expireAfterSeconds=0)
    except Exception:
        # Link expiry is enforced on every reset even if TTL cleanup is unavailable.
        logger.warning("Could not configure automatic recovery-token cleanup")


@app.exception_handler(PyMongoError)
async def database_unavailable(request, exc):
    logger.error("Database operation unavailable (%s)", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "O serviço está temporariamente indisponível. Aguarde um minuto e tente novamente."})
