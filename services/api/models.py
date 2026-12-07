from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.sql import func

from database import Base


class GameState(Base):
    __tablename__ = "game_sessions"

    id = Column(Integer, primary_key=True, default=1)
    day = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class Store(Base):
    __tablename__ = "retail_stores"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    district = Column(String, nullable=False)
    stage = Column(String, nullable=False, default="kiosk")
    cash = Column(Integer, nullable=False, default=0)
    opening_cash = Column(Integer, nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True)
    created_day = Column(Integer, nullable=False, default=1)


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    sku = Column(String, nullable=False, unique=True)
    name = Column(String, nullable=False)
    category = Column(String, nullable=False)
    unit_cost = Column(Integer, nullable=False)
    retail_price = Column(Integer, nullable=False)
    base_popularity = Column(Float, nullable=False, default=1.0)
    demand_multiplier = Column(Float, nullable=False, default=1.0)


class Inventory(Base):
    __tablename__ = "store_inventory"

    id = Column(Integer, primary_key=True)
    store_id = Column(Integer, ForeignKey("retail_stores.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, nullable=False, default=0)
    opening_quantity = Column(Integer, nullable=False, default=0)
    reorder_threshold = Column(Integer, nullable=False, default=5)
    reorder_target = Column(Integer, nullable=False, default=15)


class AutomationRule(Base):
    __tablename__ = "inventory_automation_rules"

    id = Column(Integer, primary_key=True)
    store_id = Column(Integer, ForeignKey("retail_stores.id"), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, default=True)


class CustomerVisit(Base):
    __tablename__ = "customer_visits"

    id = Column(Integer, primary_key=True)
    store_id = Column(Integer, ForeignKey("retail_stores.id"), nullable=False)
    day = Column(Integer, nullable=False)
    operation_id = Column(Integer, ForeignKey("business_operations.id"), nullable=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    quantity = Column(Integer, nullable=False, default=0)
    spend = Column(Integer, nullable=False, default=0)


class Operation(Base):
    __tablename__ = "business_operations"

    id = Column(Integer, primary_key=True)
    day = Column(Integer, nullable=False)
    type = Column(String, nullable=False)
    store_id = Column(Integer, ForeignKey("retail_stores.id"), nullable=False)
    items = Column(JSON, nullable=False, default=list)
    cash_delta = Column(Integer, nullable=False, default=0)
    stock_delta = Column(JSON, nullable=False, default=dict)
    explanation = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)


class AdaptationSnapshot(Base):
    __tablename__ = "adaptation_snapshots"

    id = Column(Integer, primary_key=True)
    day = Column(Integer, nullable=False)
    parameters = Column(JSON, nullable=False)
    sales_signals = Column(JSON, nullable=False)
    explanation = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
