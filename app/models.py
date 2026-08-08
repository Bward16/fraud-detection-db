import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class AccountType(str, enum.Enum):
    checking = "checking"
    savings = "savings"
    credit = "credit"


class AccountStatus(str, enum.Enum):
    active = "active"
    closed = "closed"
    frozen = "frozen"


class CardNetwork(str, enum.Enum):
    visa = "visa"
    mastercard = "mastercard"
    amex = "amex"
    discover = "discover"


class CardType(str, enum.Enum):
    debit = "debit"
    credit = "credit"


class CardStatus(str, enum.Enum):
    active = "active"
    blocked = "blocked"
    expired = "expired"


class Customer(Base):
    __tablename__ = "customers"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default="now()"
    )

    accounts: Mapped[list["Account"]] = relationship(back_populates="customer")


class Account(Base):
    __tablename__ = "accounts"

    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.customer_id", ondelete="CASCADE"), nullable=False
    )
    account_type: Mapped[AccountType] = mapped_column(
        Enum(AccountType, name="account_type"), nullable=False
    )
    status: Mapped[AccountStatus] = mapped_column(
        Enum(AccountStatus, name="account_status"),
        nullable=False,
        default=AccountStatus.active,
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default="now()"
    )

    customer: Mapped["Customer"] = relationship(back_populates="accounts")
    cards: Mapped[list["Card"]] = relationship(back_populates="account")

    __table_args__ = (Index("ix_accounts_customer_id", "customer_id"),)


class Card(Base):
    __tablename__ = "cards"

    card_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.account_id", ondelete="CASCADE"), nullable=False
    )
    last_four: Mapped[str] = mapped_column(String(4), nullable=False)
    network: Mapped[CardNetwork] = mapped_column(
        Enum(CardNetwork, name="card_network"), nullable=False
    )
    card_type: Mapped[CardType] = mapped_column(
        Enum(CardType, name="card_type"), nullable=False
    )
    status: Mapped[CardStatus] = mapped_column(
        Enum(CardStatus, name="card_status"),
        nullable=False,
        default=CardStatus.active,
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default="now()"
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    account: Mapped["Account"] = relationship(back_populates="cards")
    transactions: Mapped[list["Transaction"]] = relationship(back_populates="card")

    __table_args__ = (Index("ix_cards_account_id", "account_id"),)


class MerchantCategory(Base):
    __tablename__ = "merchant_categories"

    category_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    mcc_code: Mapped[str] = mapped_column(String(4), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)

    merchants: Mapped[list["Merchant"]] = relationship(back_populates="category")


class Merchant(Base):
    __tablename__ = "merchants"

    merchant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("merchant_categories.category_id"), nullable=False
    )
    country: Mapped[str] = mapped_column(String(2), nullable=False)

    category: Mapped["MerchantCategory"] = relationship(back_populates="merchants")
    transactions: Mapped[list["Transaction"]] = relationship(back_populates="merchant")

    __table_args__ = (Index("ix_merchants_category_id", "category_id"),)


class Transaction(Base):
    __tablename__ = "transactions"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    card_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cards.card_id", ondelete="CASCADE"), nullable=False
    )
    merchant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("merchants.merchant_id", ondelete="RESTRICT"), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    is_fraud: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default="now()"
    )

    card: Mapped["Card"] = relationship(back_populates="transactions")
    merchant: Mapped["Merchant"] = relationship(back_populates="transactions")
    features: Mapped["TransactionFeatures"] = relationship(
        back_populates="transaction", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_transactions_card_id_occurred_at", "card_id", "occurred_at"),
        Index("ix_transactions_merchant_id_occurred_at", "merchant_id", "occurred_at"),
        Index("ix_transactions_occurred_at", "occurred_at"),
    )


class TransactionFeatures(Base):
    """PCA-anonymized features (V1-V28) from the source Kaggle dataset.

    Kept separate from `transactions`: these 28 columns are not
    human-interpretable and are rarely touched by business queries
    (velocity checks, merchant aggregations, etc.), so splitting them
    out keeps the hot fact table narrow.
    """

    __tablename__ = "transaction_features"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transactions.transaction_id", ondelete="CASCADE"),
        primary_key=True,
    )
    v1: Mapped[float] = mapped_column(Float, nullable=False)
    v2: Mapped[float] = mapped_column(Float, nullable=False)
    v3: Mapped[float] = mapped_column(Float, nullable=False)
    v4: Mapped[float] = mapped_column(Float, nullable=False)
    v5: Mapped[float] = mapped_column(Float, nullable=False)
    v6: Mapped[float] = mapped_column(Float, nullable=False)
    v7: Mapped[float] = mapped_column(Float, nullable=False)
    v8: Mapped[float] = mapped_column(Float, nullable=False)
    v9: Mapped[float] = mapped_column(Float, nullable=False)
    v10: Mapped[float] = mapped_column(Float, nullable=False)
    v11: Mapped[float] = mapped_column(Float, nullable=False)
    v12: Mapped[float] = mapped_column(Float, nullable=False)
    v13: Mapped[float] = mapped_column(Float, nullable=False)
    v14: Mapped[float] = mapped_column(Float, nullable=False)
    v15: Mapped[float] = mapped_column(Float, nullable=False)
    v16: Mapped[float] = mapped_column(Float, nullable=False)
    v17: Mapped[float] = mapped_column(Float, nullable=False)
    v18: Mapped[float] = mapped_column(Float, nullable=False)
    v19: Mapped[float] = mapped_column(Float, nullable=False)
    v20: Mapped[float] = mapped_column(Float, nullable=False)
    v21: Mapped[float] = mapped_column(Float, nullable=False)
    v22: Mapped[float] = mapped_column(Float, nullable=False)
    v23: Mapped[float] = mapped_column(Float, nullable=False)
    v24: Mapped[float] = mapped_column(Float, nullable=False)
    v25: Mapped[float] = mapped_column(Float, nullable=False)
    v26: Mapped[float] = mapped_column(Float, nullable=False)
    v27: Mapped[float] = mapped_column(Float, nullable=False)
    v28: Mapped[float] = mapped_column(Float, nullable=False)

    transaction: Mapped["Transaction"] = relationship(back_populates="features")
