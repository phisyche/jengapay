from datetime import datetime, timezone
from sqlalchemy import LargeBinary, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))  # diaspora|vendor|inspector|admin
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    kyc_status: Mapped[str] = mapped_column(String(20), default="unverified")  # unverified|verified
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # two-factor + login protection (see app/twofa.py)
    totp_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)  # Fernet-encrypted, never returned after setup
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    totp_last_counter: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # replay guard
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RecoveryCode(Base):
    __tablename__ = "recovery_codes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(60))
    payout_type: Mapped[str] = mapped_column(String(10))  # paybill|till|phone|bank
    payout_account: Mapped[str] = mapped_column(String(40))
    payout_reference: Mapped[str | None] = mapped_column(String(40), nullable=True)
    kra_pin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    county: Mapped[str | None] = mapped_column(String(60), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|verified|suspended
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    commission_bps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # our cut of each payout to this merchant (ASSUMED, set per agreement)
    partner_slug: Mapped[str | None] = mapped_column(String(30), nullable=True, unique=True)  # set once an API partnership exists


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(30))  # house_build|business_startup|land|school_fees|other
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    county: Mapped[str | None] = mapped_column(String(60), nullable=True)
    budget_minor: Mapped[int] = mapped_column(BigInteger)  # KES cents
    require_inspector: Mapped[bool] = mapped_column(Boolean, default=False)
    require_receipt: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # receipt or delivery note needed before release
    staged: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # tranches must be released in order
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    duration_days: Mapped[int | None] = mapped_column(Integer, nullable=True)   # planned length; start = created_at
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # owner|inspector|viewer


class Milestone(Base):
    __tablename__ = "milestones"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    # PLANNED -> SUBMITTED -> (VERIFIED) -> PAYOUT_PENDING -> PAID | PAYOUT_FAILED
    status: Mapped[str] = mapped_column(String(20), default="PLANNED")
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    pay_ref: Mapped[str | None] = mapped_column(String(60), nullable=True)  # per-payment account ref, e.g. a student admission number
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    milestone_id: Mapped[int] = mapped_column(ForeignKey("milestones.id"), index=True)
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    url: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(14), default="photo", server_default="photo")  # photo|receipt|delivery_note
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FxQuote(Base):
    __tablename__ = "fx_quotes"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    source_ccy: Mapped[str] = mapped_column(String(3))
    source_minor: Mapped[int] = mapped_column(BigInteger)
    mid_rate_ppm: Mapped[int] = mapped_column(BigInteger)
    rate_ppm: Mapped[int] = mapped_column(BigInteger)  # customer rate, KES per unit x 1e6
    fee_source_minor: Mapped[int] = mapped_column(BigInteger)
    gross_kes: Mapped[int] = mapped_column(BigInteger)
    fee_kes: Mapped[int] = mapped_column(BigInteger)
    net_kes: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    method: Mapped[str] = mapped_column(String(16), default="card")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Funding(Base):
    __tablename__ = "fundings"
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    quote_id: Mapped[str] = mapped_column(ForeignKey("fx_quotes.id"), unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|succeeded|failed
    provider_ref: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    checkout_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    method: Mapped[str] = mapped_column(String(16), default="card")  # card|mpesa_stk|mpesa_paybill|bank
    receipt: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)  # M-Pesa receipt / bank ref
    payer_phone: Mapped[str | None] = mapped_column(String(70), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    proof_ref: Mapped[str | None] = mapped_column(String(60), nullable=True)   # sender-supplied bank reference
    proof_url: Mapped[str | None] = mapped_column(String(300), nullable=True)   # link to the transfer slip
    source_ccy: Mapped[str] = mapped_column(String(3))
    source_minor: Mapped[int] = mapped_column(BigInteger)
    gross_kes: Mapped[int] = mapped_column(BigInteger)
    fee_kes: Mapped[int] = mapped_column(BigInteger)
    net_kes: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UnmatchedPayment(Base):
    """Money that reached the paybill but could not be tied to a pending funding. Sits in ledger account suspense:unmatched."""
    __tablename__ = "unmatched_payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    receipt: Mapped[str] = mapped_column(String(40), unique=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    msisdn: Mapped[str | None] = mapped_column(String(70), nullable=True)
    bill_ref: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reason: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(12), default="open")  # open|allocated|refunded
    funding_id: Mapped[int | None] = mapped_column(ForeignKey("fundings.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Payout(Base):
    __tablename__ = "payouts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    milestone_id: Mapped[int] = mapped_column(ForeignKey("milestones.id"), index=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    idempotency_key: Mapped[str] = mapped_column(String(60), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|succeeded|failed
    provider_ref: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    commission_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")  # kept by us; amount_minor is what the merchant receives
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class LedgerTxn(Base):
    __tablename__ = "ledger_txns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    ref_type: Mapped[str] = mapped_column(String(20))
    ref_id: Mapped[int] = mapped_column(Integer)
    memo: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    txn_id: Mapped[int] = mapped_column(ForeignKey("ledger_txns.id"), index=True)
    account: Mapped[str] = mapped_column(String(60), index=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger)  # signed; txn entries sum to 0 PER CURRENCY
    currency: Mapped[str] = mapped_column(String(3), default="KES", server_default="KES")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True, nullable=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(String(400), nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Upload(Base):
    """User-uploaded proof (photo, receipt, slip). Stored in the database so it survives container restarts."""
    __tablename__ = "uploads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    filename: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Message(Base):
    """Outbound SMS/WhatsApp. Queued in the same transaction as the event, sent afterwards by the messenger."""
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    channel: Mapped[str] = mapped_column(String(10), default="sms")
    to_phone: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)  # queued|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class WalletTxn(Base):
    """Customer multi-currency wallet activity. Balances live in the ledger (wallet:<user>:<ccy>)."""
    __tablename__ = "wallet_txns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # deposit|convert|fund
    status: Mapped[str] = mapped_column(String(10), default="completed")  # pending|completed|rejected
    ccy: Mapped[str] = mapped_column(String(3))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    to_ccy: Mapped[str | None] = mapped_column(String(3), nullable=True)
    to_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rate_ppm: Mapped[int | None] = mapped_column(BigInteger, nullable=True)   # units of to_ccy per 1 ccy, x1e6, customer rate
    mid_ppm: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Invoice(Base):
    """Every money movement is backed by one. System-generated; vendors and users can attach supporting documents."""
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(24), unique=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)  # funding|payout|deposit|exchange
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)  # bill-to
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True, nullable=True)
    milestone_id: Mapped[int | None] = mapped_column(ForeignKey("milestones.id"), index=True, nullable=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), nullable=True)
    ref_type: Mapped[str] = mapped_column(String(12))
    ref_id: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    subtotal_minor: Mapped[int] = mapped_column(BigInteger)
    fee_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    total_minor: Mapped[int] = mapped_column(BigInteger)
    lines: Mapped[str] = mapped_column(Text)  # JSON [{desc, amount_minor}]
    status: Mapped[str] = mapped_column(String(8), default="issued")  # issued|paid|void
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (UniqueConstraint("ref_type", "ref_id", "kind"),)


class InvoiceDoc(Base):
    __tablename__ = "invoice_docs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    url: Mapped[str] = mapped_column(String(500))   # safe_url(): https or /files/<id>
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16), default="other")  # vendor_invoice|receipt|delivery_note|etims|other
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PartnerOrder(Base):
    """What the partner store confirmed to us for one shopping order (voucher issued, till spend reported)."""
    __tablename__ = "partner_orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    milestone_id: Mapped[int] = mapped_column(ForeignKey("milestones.id"), unique=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    external_ref: Mapped[str] = mapped_column(String(60), unique=True)
    voucher_code: Mapped[str] = mapped_column(String(40))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    spent_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    recipient_name: Mapped[str] = mapped_column(String(100))
    recipient_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="issued")  # issued|partial|redeemed
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # set once escrow covers the order; voucher is then valid
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PartnerTxn(Base):
    __tablename__ = "partner_txns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("partner_orders.id"), index=True)
    txn_ref: Mapped[str] = mapped_column(String(60), unique=True)   # the store's till receipt number; idempotency key
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    items: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON from the store
    branch: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WaitlistEntry(Base):
    __tablename__ = "waitlist"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)   # stored lower-case
    name: Mapped[str] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(40))
    interest: Mapped[str] = mapped_column(String(20))
    lang: Mapped[str] = mapped_column(String(2), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FxRate(Base):
    """Append-only history of KES per 1 unit of a currency. The newest row per currency is the live rate."""
    __tablename__ = "fx_rates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ccy: Mapped[str] = mapped_column(String(3), index=True)
    rate_ppm: Mapped[int] = mapped_column(BigInteger)   # KES per unit x 1e6
    source: Mapped[str] = mapped_column(String(12))     # er-api | manual
    provider_ts: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AppSetting(Base):
    """Admin-editable settings (pricing). Env values are the defaults; a row here overrides them."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
