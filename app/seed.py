"""Demo data. Idempotent: does nothing if the demo users already exist."""
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import services as svc
from .config import settings
from .models import Project, ProjectMember, User, Vendor, utcnow
from .security import hash_password

D = "@demo.jengapay"


def seed_demo(db: Session):
    if db.scalar(select(User).where(User.email == "wanjiru" + D)):
        seed_farm(db)
        seed_shop(db)
        return
    pw = hash_password(settings.demo_password)

    def user(handle, name, role, country, kyc="verified"):
        u = User(email=handle + D, name=name, role=role, country=country, kyc_status=kyc, password_hash=pw)
        db.add(u)
        db.flush()
        return u

    wanjiru = user("wanjiru", "Wanjiru Kamau (Dubai)", "diaspora", "AE")
    brian = user("brian", "Brian Otieno (Doha)", "diaspora", "QA", kyc="unverified")
    grace = user("grace", "Grace Kamau (family, Thika)", "family", "KE")
    peter = user("inspector", "Eng. Peter Mutua (site inspector)", "inspector", "KE")

    def vendor(handle, name, cat, ptype, acct, county, kra, ref=None, status="verified", with_user=True):
        u = user(handle, name, "vendor", "KE") if with_user else None
        v = Vendor(name=name, category=cat, payout_type=ptype, payout_account=acct, payout_reference=ref, kra_pin=kra,
                   county=county, user_id=u.id if u else None, status=status)
        db.add(v)
        db.flush()
        return v

    hardware = vendor("hardware", "Kiambu Ridge Hardware", "Building materials", "paybill", "522522", "Kiambu", "A001234567B", "WANJIRU-HSE")
    builders = vendor("builders", "Mwangi & Sons Construction", "Contractor", "phone", "254700000001", "Thika", "A007654321C")
    roofing = vendor("roofing", "Savannah Roofing Ltd", "Roofing", "till", "5012345", "Nairobi", "P051122334D")
    electric = vendor("electric", "Brightline Electricals", "Electrical & plumbing", "paybill", "400200", "Thika", "A009988776E", "BL-0042")
    fittings = vendor("fitout", "Juja Shop Fitters", "Shop fit-out", "till", "5098765", "Juja", "A001112223F")
    vendor("steel", "Rift Steel Fabricators", "Steel & welding", "paybill", "600100", "Nakuru", "A004445556G", status="pending")
    db.commit()

    def fund(user_, proj, ccy, amount, days_ago, confirm=True):
        q = svc.make_quote(db, user_, ccy, round(amount * 100))
        f = svc.start_funding(db, user_, proj, q.id, f"seed-{proj.id}-{ccy}-{days_ago}-{amount}")
        if confirm:
            svc.confirm_funding(db, f.provider_ref, True, f.source_minor, f.source_ccy)
        db.commit()
        f.created_at = utcnow() - timedelta(days=days_ago, hours=3)
        db.commit()
        return f

    def milestone(owner, proj, title, vendor_, kes, steps):
        m = svc.create_milestone(db, owner, proj, title, vendor_.id, round(kes * 100))
        db.commit()
        vuser = db.get(User, vendor_.user_id)
        if steps >= 1:
            svc.add_evidence(db, vuser, m, f"https://photos.example.com/jengapay-demo/{m.id}-site.jpg", "Work completed and photographed on site.", -1.0333, 37.0693)
            db.commit()
        if steps >= 2:
            svc.verify_milestone(db, peter, m)
            db.commit()
        if steps >= 3:
            po = svc.approve_milestone(db, owner, proj, m)
            db.commit()
            po.provider_ref = f"mockpay_seed{po.id:04d}"
            svc.settle_payout(db, po, True, po.provider_ref, None)
            db.commit()
        return m

    # Project 1: house build, inspector required, family member watching
    home = Project(owner_id=wanjiru.id, name="Family home, Thika", kind="house_build", county="Kiambu", budget_minor=450_000_000,
                   require_inspector=True, description="Three-bedroom bungalow on the family plot, built in five stages.")
    db.add(home)
    db.flush()
    db.add_all([ProjectMember(project_id=home.id, user_id=wanjiru.id, role="owner"),
                ProjectMember(project_id=home.id, user_id=peter.id, role="inspector"),
                ProjectMember(project_id=home.id, user_id=grace.id, role="viewer")])
    db.commit()
    fund(wanjiru, home, "USD", 12000, 41)
    fund(wanjiru, home, "AED", 25000, 12)
    milestone(wanjiru, home, "Site clearing and survey", hardware, 150_000, 3)
    milestone(wanjiru, home, "Foundation and slab", builders, 650_000, 3)
    milestone(wanjiru, home, "Walling to ring beam", builders, 900_000, 1)  # waiting for inspector
    milestone(wanjiru, home, "Roofing and gutters", roofing, 700_000, 0)
    milestone(wanjiru, home, "Electrical and plumbing", electric, 500_000, 0)

    # Project 2: business start-up, funding still pending at the processor
    shop = Project(owner_id=brian.id, name="Juja mini-mart", kind="business_startup", county="Kiambu", budget_minor=120_000_000,
                   description="Neighbourhood shop: fit-out, licences and opening stock.")
    db.add(shop)
    db.flush()
    db.add(ProjectMember(project_id=shop.id, user_id=brian.id, role="owner"))
    db.commit()
    fund(brian, shop, "QAR", 2500, 1, confirm=False)
    milestone(brian, shop, "Shop fit-out and shelving", fittings, 300_000, 0)
    db.commit()
    seed_farm(db)
    seed_shop(db)


def seed_farm(db: Session):
    """Farming/service workflow demo: staged tranches, pay agro-vets by Till/Paybill, receipts before release.
    Idempotent and safe to run on a database that already holds the older demo data."""
    if db.scalar(select(User).where(User.email == "agrovet" + D)):
        return
    pw = hash_password(settings.demo_password)
    by = lambda h: db.scalar(select(User).where(User.email == h + D))

    def user(handle, name, role, country, kyc="verified"):
        u = by(handle)
        if not u:
            u = User(email=handle + D, name=name, role=role, country=country, kyc_status=kyc, password_hash=pw)
            db.add(u)
            db.flush()
        return u

    user("admin", "Admin (demo)", "admin", "KE")
    wanjiru, grace = by("wanjiru"), by("grace")

    def vendor(handle, name, cat, ptype, acct, county, kra, ref=None):
        u = user(handle, name, "vendor", "KE")
        v = Vendor(name=name, category=cat, payout_type=ptype, payout_account=acct, payout_reference=ref, kra_pin=kra, county=county, user_id=u.id, status="verified")
        db.add(v)
        db.flush()
        return u, v

    _, agrovet = vendor("agrovet", "Nyeri Agrovet & Seeds", "Agro-inputs", "till", "5123456", "Nyeri", "A002223334H")
    _, drip = vendor("irrigation", "DripTech Kenya", "Irrigation", "paybill", "700700", "Nakuru", "A003334445J", "FARM-IRR")
    hands_u, hands = vendor("farmhands", "Mathenge Farm Services", "Farm labour", "phone", "254711000002", "Nyeri", "A005556667K")
    db.commit()

    farm = Project(owner_id=wanjiru.id, name="Nyeri avocado farm", kind="farming", county="Nyeri", budget_minor=84_000_000,
                   require_receipt=True, staged=True,
                   description="Two acres of Hass avocado: land prep, seedlings and fertiliser, drip irrigation, then labour. Paid in tranches.")
    db.add(farm)
    db.flush()
    db.add_all([ProjectMember(project_id=farm.id, user_id=wanjiru.id, role="owner"), ProjectMember(project_id=farm.id, user_id=grace.id, role="viewer")])
    db.commit()
    q = svc.make_quote(db, wanjiru, "KES", 700_000 * 100, "mpesa_paybill")
    f = svc.start_funding(db, wanjiru, farm, q.id, "seed-farm-kes", "mpesa_paybill")
    svc.confirm_funding(db, f.provider_ref, True, f.source_minor, "KES", receipt="SEEDFARM01")
    db.commit()
    f.created_at = utcnow() - timedelta(days=9)
    db.commit()

    def ms(title, v, kes, evidence=()):
        m = svc.create_milestone(db, wanjiru, farm, title, v.id, round(kes * 100))
        db.commit()
        for kind, note in evidence:
            svc.add_evidence(db, db.get(User, v.user_id), m, f"https://photos.example.com/jengapay-demo/farm-{m.id}-{kind}.jpg", note, -0.4167, 36.9500, kind)
            db.commit()
        return m

    m1 = ms("Land preparation and ploughing", hands, 120_000, [("photo", "Two acres ploughed and harrowed."), ("delivery_note", "Signed by the farm manager, 2 tractor days.")])
    po = svc.approve_milestone(db, wanjiru, farm, m1)
    db.commit()
    po.provider_ref = f"mockpay_seedfarm{po.id:04d}"
    svc.settle_payout(db, po, True, po.provider_ref, None)
    db.commit()
    ms("Seeds, seedlings and fertiliser", agrovet, 280_000, [("receipt", "Till receipt: 400 Hass seedlings, 20 bags DAP."), ("photo", "Seedlings delivered at the farm gate.")])  # ready to approve
    ms("Drip irrigation kit and install", drip, 350_000)
    ms("Planting, weeding and spraying labour", hands, 90_000)
    db.commit()


def seed_shop(db: Session):
    """Merchants for vouchers, wholesale goods and school fees, plus two sample orders.
    Brand and school names are DEMO placeholders: real vouchers need an agreement with each merchant."""
    from .crud import OrderIn, create_order
    if db.scalar(select(User).where(User.email == "naivas" + D)):
        return
    pw = hash_password(settings.demo_password)

    def merchant(handle, name, cat, ptype, acct, county, kra, ref=None):
        u = User(email=handle + D, name=name, role="vendor", country="KE", kyc_status="verified", password_hash=pw)
        db.add(u)
        db.flush()
        v = Vendor(name=name, category=cat, payout_type=ptype, payout_account=acct, payout_reference=ref, kra_pin=kra, county=county, user_id=u.id, status="verified")
        db.add(v)
        db.flush()
        return u, v

    _, naivas = merchant("naivas", "Naivas (demo)", "Supermarket", "till", "5200100", "Nairobi", "P051000001A")
    merchant("kaniniharaka", "Kanini Haraka (demo)", "Supermarket", "paybill", "888800", "Machakos", "P051000002B", "VOUCHER")
    merchant("eastleigh", "Eastleigh Wholesale Mart (demo)", "Wholesale", "till", "5200200", "Nairobi", "P051000003C")
    merchant("kariokor", "Kariokor Bulk Traders (demo)", "Wholesale", "paybill", "888900", "Nairobi", "P051000004D", "BULK")
    merchant("nakurucereals", "Nakuru Cereals Wholesalers (demo)", "Wholesale", "till", "5200300", "Nakuru", "P051000005E")
    _, school = merchant("thikaacademy", "Thika Hills Academy (demo)", "School", "paybill", "400400", "Kiambu", "P051000006F")
    merchant("mkjunior", "Mount Kenya Junior School (demo)", "School", "paybill", "400500", "Nyeri", "P051000007G")
    db.commit()
    wanjiru = db.scalar(select(User).where(User.email == "wanjiru" + D))
    o = create_order(OrderIn(type="voucher", vendor_id=naivas.id, amount_kes=10_000, recipient_name="Grace Kamau", recipient_phone="0712345678",
                             note="Groceries for the month"), wanjiru, db)
    p = db.get(Project, o["project_id"])
    q = svc.make_quote(db, wanjiru, "KES", 10_200 * 100, "mpesa_paybill")
    f = svc.start_funding(db, wanjiru, p, q.id, "seed-voucher", "mpesa_paybill")
    svc.confirm_funding(db, f.provider_ref, True, f.source_minor, "KES", receipt="SEEDVOUCH1")
    create_order(OrderIn(type="school_fees", vendor_id=school.id, amount_kes=45_000, recipient_name="Amani Njoroge", student_name="Amani Njoroge",
                         admission_no="ADM-4411", term="Term 1 2027"), wanjiru, db)
    db.commit()


def seed_partners(db: Session):
    """Idempotent: partner-store config (commission is an ASSUMED 2%; real terms come from each agreement), Quickmart, and demo wallets."""
    from . import commerce, pricing
    from .models import WalletTxn
    pw = hash_password(settings.demo_password)
    if not db.scalar(select(User).where(User.email == "quickmart" + D)):
        u = User(email="quickmart" + D, name="Quickmart (demo)", role="vendor", country="KE", kyc_status="verified", password_hash=pw)
        db.add(u)
        db.flush()
        db.add(Vendor(name="Quickmart (demo)", category="Supermarket", payout_type="till", payout_account="5200150", kra_pin="P051000008H", county="Nairobi", user_id=u.id, status="verified"))
        db.flush()
    for name, slug in (("Naivas (demo)", "naivas"), ("Kanini Haraka (demo)", "kanini-haraka"), ("Quickmart (demo)", "quickmart")):
        v = db.scalar(select(Vendor).where(Vendor.name == name))
        if v and not v.partner_slug:
            v.partner_slug, v.commission_bps = slug, pricing.get()["partner_commission_bps"]
    for email, ccy, amt in (("wanjiru", "USD", 500_00), ("wanjiru", "AED", 1_500_00)):
        u = db.scalar(select(User).where(User.email == email + D))
        if u and not db.scalar(select(WalletTxn.id).where(WalletTxn.user_id == u.id, WalletTxn.kind == "deposit", WalletTxn.ccy == ccy)):
            tx = WalletTxn(user_id=u.id, kind="deposit", status="pending", ccy=ccy, amount_minor=amt)
            db.add(tx)
            db.flush()
            tx.reference = f"JPW{tx.id}"
            commerce.complete_deposit(db, tx)
    db.commit()
