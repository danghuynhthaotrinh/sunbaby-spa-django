# -*- coding: utf-8 -*-
"""Nạp dữ liệu từ file Excel (đã chuyển thành seed_data.json) vào các model của dự án Sunbaby Spa.

Chạy:
    python manage.py import_spa_data --json seed_data.json --dry-run   # chạy thử, không lưu
    python manage.py import_spa_data --json seed_data.json             # nạp thật

Chạy lại nhiều lần không bị trùng (dùng update_or_create theo mã).
LƯU Ý: bản ghi đã có cùng mã (NCC-01.., OIL-01.., ...) sẽ bị cập nhật theo dữ liệu Excel.
"""
import json
import re
from collections import defaultdict
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from inventory.models import GoodsReceipt, Item, Supplier, TheKho
from operations.models import (LaundryShipment, LaundryShipmentDetail,
                               LinenTracking, ServiceOrder)
from services.models import BOMItem, ServicePackage
from shifts.models import ServiceOrderDetail, ServiceOrderLine

ROLE_MAP = {"GIAT_UI": "THU_KHO"}  # hệ thống chưa có vai trò GIAT_UI -> dùng THU_KHO (vào được module Giặt ủi)
GROUP_MAP = {
    "Massage Full Body": "MASSAGE", "Massage Foot": "MASSAGE", "Massage Thái": "MASSAGE",
    "Massage 2 Staff": "MASSAGE", "Gội Đầu Dưỡng Sinh": "CHAM_SOC",
    "Chăm Sóc Chuyên Biệt": "CHAM_SOC", "Nails & Eyelash": "CHAM_SOC",
    "Xông Hơi Thảo Dược": "TAM", "VIP Combo": "KHAC",
}
ORDER_STATUS = {"Đã hoàn thành": "COMPLETED", "Đang phục vụ": "SERVING", "Đã hủy & Hoàn kho": "CANCELLED"}
LAUNDRY_STATUS = {"Đã hoàn thành": "COMPLETED", "Đang giặt tại xưởng": "SENT"}
LINEN_WORDS = [("trải", "LIN-01"), ("quấn", "LIN-02"), ("lụa", "LIN-03")]
LOAI_OUT = "Trừ kho ca dịch vụ"


def aware(s):
    if not s:
        return None
    d = parse_datetime(s)
    return timezone.make_aware(d) if timezone.is_naive(d) else d


def parse_customer(text):
    name, _, phone = (text or "").partition(" - ")
    return name.strip(), phone.strip()


def parse_linen_detail(text):
    """'35 khăn trải lớn, 45 khăn quấn đầu, 10 bộ đồ lụa' -> {'LIN-01': 35, ...}"""
    out = {}
    for qty, label in re.findall(r"(\d+)\s+([^,]+)", text or ""):
        for word, sku in LINEN_WORDS:
            if word in label:
                out[sku] = out.get(sku, 0) + int(qty)
                break
        else:
            raise CommandError(f"Không nhận ra loại đồ vải: {label!r}")
    return out


class Command(BaseCommand):
    help = "Nạp dữ liệu spa từ seed_data.json vào database."

    def add_arguments(self, p):
        p.add_argument("--json", default="seed_data.json")
        p.add_argument("--password", default="Spa@12345", help="Mật khẩu tạm cho tài khoản nhân viên MỚI tạo")
        p.add_argument("--dry-run", action="store_true", help="Chạy thử rồi hoàn tác, không lưu gì")

    def handle(self, *args, **o):
        try:
            D = json.load(open(o["json"], encoding="utf-8"))
        except FileNotFoundError:
            raise CommandError(f"Không thấy file {o['json']} (đặt cùng thư mục với manage.py).")
        try:
            with transaction.atomic():
                self.run(D, o["password"])
                if o["dry_run"]:
                    raise _DryRun()
        except _DryRun:
            self.stdout.write(self.style.WARNING("DRY-RUN: đã hoàn tác, chưa lưu gì."))

    def log(self, label, n):
        self.stdout.write(f"  {label}: {n}")

    def run(self, D, password):
        User = get_user_model()

        # 1. Tài khoản nhân viên
        users = {}
        for u in D["users"]:
            obj, created = User.objects.update_or_create(
                username=u["username"],
                defaults={"full_name": u["full_name"], "email": u["email"],
                          "role": ROLE_MAP.get(u["role"], u["role"]), "is_active": u["is_active"]})
            if created:
                obj.set_password(password)
                obj.save(update_fields=["password"])
            users[u["staff_code"]] = obj
        self.log("Nhân viên", len(users))

        # 2. Nhà cung cấp
        sups = {}
        for s in D["suppliers"]:
            kind = "LAUNDRY" if "giặt" in s["supplier_type"].lower() else "GOODS"
            sups[s["code"]], _ = Supplier.objects.update_or_create(
                code=s["code"], defaults={"name": s["name"], "phone": s["phone"], "supplier_type": kind})
        self.log("Nhà cung cấp", len(sups))

        # 3. Vật tư (tồn = tồn cuối trên thẻ kho)
        items = {}
        for i in D["items"]:
            items[i["sku"]], _ = Item.objects.update_or_create(sku=i["sku"], defaults={
                "name": i["name"], "category": i["category"], "supplier": sups[i["supplier"]],
                "standard_unit": i["standard_unit"], "import_unit": i["import_unit"],
                "conversion_rate": Decimal(str(i["conversion_rate"])),
                "stock": Decimal(str(i["clean_stock"])), "min_stock": Decimal(str(i["min_stock"])),
                "is_linen": i["is_linen"], "import_price": Decimal(str(i["import_price"]))})
        self.log("Vật tư", len(items))

        # 4. Gói dịch vụ + định mức BOM
        pk_ = {}
        for s in D["services"]:
            pk_[s["service_code"]], _ = ServicePackage.objects.update_or_create(
                ma_goi=s["service_code"], defaults={
                    "ten": s["name"], "nhom": GROUP_MAP.get(s["group"], "KHAC"),
                    "thoi_luong_phut": s["duration_minutes"], "gia_ban": s["retail_price"],
                    "mo_ta": f'{s["group"]} - Nhân sự: {s["staff_required"]}', "dang_ban": True})
        for b in D["service_bom"]:
            BOMItem.objects.update_or_create(
                goi=pk_[b["service"]], vat_tu=items[b["item"]],
                defaults={"dinh_luong": Decimal(str(b["standard_quantity"])), "ghi_chu": b["note"]})
        self.log("Gói dịch vụ", len(pk_))
        self.log("Định mức BOM", len(D["service_bom"]))

        # 5. Phiếu nhập kho (created_at là auto_now_add -> ghi đè bằng update)
        for g in D["goods_receipts"]:
            r, _ = GoodsReceipt.objects.update_or_create(
                receipt_code=g["receipt_code"], defaults={
                    "supplier": sups[g["supplier"]], "created_by": users[g["created_by"]],
                    "total_amount": Decimal(str(g["total_amount"])), "payment_method": g["payment_method"],
                    "note": g["note"], "status": g["status"]})
            GoodsReceipt.objects.filter(pk=r.pk).update(created_at=aware(g["created_at"]))
        self.log("Phiếu nhập kho", len(D["goods_receipts"]))

        # 6. Thẻ kho
        for m in D["stock_movements"]:
            TheKho.objects.update_or_create(
                item=items[m["item"]], chung_tu=m["reference_code"], ngay=aware(m["created_at"]),
                loai_bien_dong=m["movement_type"],
                defaults={"so_luong": Decimal(str(m["quantity"])), "ton_cuoi": Decimal(str(m["balance_after"]))})
        self.log("Thẻ kho", len(D["stock_movements"]))

        # 7. Ca dịch vụ (+ chi tiết khách; dòng định mức chỉ tạo cho ca có phát sinh trừ kho trên thẻ kho)
        deducted = defaultdict(list)
        for m in D["stock_movements"]:
            if m["movement_type"] == LOAI_OUT:
                deducted[m["reference_code"]].append(m)
        dirty, in_service = defaultdict(int), defaultdict(int)
        for c in D["service_orders"]:
            status = ORDER_STATUS[c["status"]]
            order, _ = ServiceOrder.objects.update_or_create(
                order_code=c["order_code"], defaults={
                    "service": pk_[c["service"]], "staff": users[c["staff"]], "room": c["room_number"],
                    "status": status, "completed_at": aware(c["completed_at"])})
            ServiceOrder.objects.filter(pk=order.pk).update(started_at=aware(c["started_at"]))
            name, phone = parse_customer(c["customer"])
            ServiceOrderDetail.objects.update_or_create(order=order, defaults={
                "customer_name": name, "customer_phone": phone, "note": c["note"][:255]})
            for m in deducted.get(c["order_code"], []):
                item = items[m["item"]]
                qty = abs(Decimal(str(m["quantity"])))
                ServiceOrderLine.objects.update_or_create(
                    order=order, item=item, defaults={"quantity": qty, "is_linen": item.is_linen})
                if item.is_linen:
                    if status == "COMPLETED":
                        dirty[item.sku] += int(qty)
                    elif status == "SERVING":
                        in_service[item.sku] += int(qty)
        self.log("Ca dịch vụ", len(D["service_orders"]))

        # 8. Phiếu giặt ủi
        laundry = defaultdict(int)
        for l in D["laundry_shipments"]:
            status = LAUNDRY_STATUS[l["status"]]
            sh, _ = LaundryShipment.objects.update_or_create(
                shipment_code=l["shipment_code"], defaults={
                    "supplier": sups[l["supplier"]], "responsible": users[l["staff"]],
                    "created_by": users[l["staff"]], "sent_at": aware(l["sent_date"]),
                    "expected_at": aware(l["expected_return_date"]), "received_at": aware(l["actual_return_date"]),
                    "unit_price": 5000, "status": status})
            for sku, qty in parse_linen_detail(l["detail"]).items():
                LaundryShipmentDetail.objects.update_or_create(
                    shipment=sh, item=items[sku],
                    defaults={"sent_qty": qty, "received_qty": qty if status == "COMPLETED" else 0})
                if status == "SENT":
                    laundry[sku] += qty
        self.log("Phiếu giặt ủi", len(D["laundry_shipments"]))

        # 9. Theo dõi đồ vải: sạch = tồn kho; bẩn = đồ của ca đã hoàn thành; đang giặt = phiếu chưa nhận về
        for sku, item in items.items():
            if item.is_linen:
                LinenTracking.objects.update_or_create(item=item, defaults={
                    "clean_qty": int(item.stock), "in_service_qty": in_service[sku],
                    "dirty_qty": dirty[sku], "laundry_qty": laundry[sku]})
        self.stdout.write(self.style.SUCCESS("Nạp dữ liệu xong."))


class _DryRun(Exception):
    pass
