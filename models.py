
from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, UniqueConstraint, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db import Base

class Branch(Base):
    __tablename__ = "branches"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)

class Inventory(Base):
    __tablename__ = "inventory"
    id = Column(Integer, primary_key=True, autoincrement=True)
    branch_id = Column(Integer, ForeignKey("branches.id"), nullable=False)
    cube_type = Column(String, nullable=False)  # "manufactured" | "resell"
    quantity = Column(Integer, default=0, nullable=False)
    __table_args__ = (UniqueConstraint("branch_id", "cube_type", name="uix_inv_branch_type"),)
    branch = relationship("Branch")

class Buyer(Base):
    __tablename__ = "buyers"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    phone = Column(String, unique=True, nullable=False)

class Sale(Base):
    __tablename__ = "sales"
    id = Column(Integer, primary_key=True)
    branch_id = Column(Integer, ForeignKey("branches.id"), nullable=False)
    buyer_id = Column(Integer, ForeignKey("buyers.id"), nullable=True)
    buyer_name = Column(String, nullable=True)
    buyer_phone = Column(String, nullable=True)
    cube_type = Column(String, nullable=False)  # "manufactured" | "resell"
    unit_price = Column(Float, nullable=False)
    quantity = Column(Integer, nullable=False)
    total_amount = Column(Float, nullable=False)
    payment_method = Column(String, nullable=False)  # "cash" | "debt"
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    branch = relationship("Branch")
    buyer = relationship("Buyer")

class DebtEntry(Base):
    __tablename__ = "debt_entries"
    id = Column(Integer, primary_key=True)
    branch_id = Column(Integer, ForeignKey("branches.id"), nullable=True)
    buyer_id = Column(Integer, ForeignKey("buyers.id"), nullable=True)
    buyer_name = Column(String, nullable=True)
    buyer_phone = Column(String, nullable=True)
    amount = Column(Float, nullable=False)
    kind = Column(String, nullable=False)  # "add" | "settle"
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    branch = relationship("Branch")
    buyer = relationship("Buyer")
