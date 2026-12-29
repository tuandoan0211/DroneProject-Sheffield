"""C5: bỏ khung ngoài ảnh, bỏ khung trùng (NMS) và bỏ mảnh vật bị cắt ở mép ô.

Chạy: python scripts/loc_box.py --lan <tên lần chạy của nhan_dien.py>
Ra:   data/yolo/<lần>/khung.geojson, loc_box.json (số khung trước/sau từng bước)

Mọi phép đo trên lưới mét. IoU = giao / hợp. Tỉ lệ mảnh = giao / diện tích khung NHỎ.
"""
import argparse
from collections import Counter

import numpy as np
import shapely
from pyproj import Transformer
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from shapely.geometry import shape

import chung
from chung import cau_hinh, dat_hien_hanh, doc_json, ghi_json, mat_na, mo_anh_lam_viec

def iou(a, b):
    giao = a.intersection(b).area
    return giao / (a.area + b.area - giao) if giao else 0.0





def ti_le_trong_anh(anh, hinh):
    """Phần diện tích khung nằm trên pixel có dữ liệu (mẫu số: mọi pixel của khung, kể cả ngoài ảnh)."""
    w = from_bounds(*hinh.bounds, transform=anh.transform)
    c0, h0 = int(np.floor(w.col_off)), int(np.floor(w.row_off))
    rong, cao = int(np.ceil(w.width)) + 2, int(np.ceil(w.height)) + 2
    trong_khung = geometry_mask([hinh], (cao, rong), anh.window_transform(Window(c0, h0, rong, cao)), invert=True)
    hop_le = np.zeros((cao, rong), bool)
    a0, b0, a1, b1 = max(c0, 0), max(h0, 0), min(c0 + rong, anh.width), min(h0 + cao, anh.height)
    if a1 > a0 and b1 > b0:
        hop_le[b0 - h0:b1 - h0, a0 - c0:a1 - c0] = mat_na(anh, window=Window(a0, b0, a1 - a0, b1 - b0))
    return float((trong_khung & hop_le).sum() / max(trong_khung.sum(), 1))


def nms(box, nguong):
    """Xét khung tin cậy cao trước, bỏ khung cùng lớp có IoU > ngưỡng với khung đã giữ."""
    giu = []
    for b in sorted(box, key=lambda b: -b["tin_cay"]):
        if all(b["lop"] != g["lop"] or iou(b["hinh"], g["hinh"]) <= nguong for g in giu):
            giu.append(b)
    return giu


def bo_manh(box, lop_ap_dung, nguong):
    """Bỏ khúc vật bị cắt ở mép ô khi ô bên cạnh đã thấy trọn vật.

    Khúc nhỏ nên IoU thấp, NMS không bắt được. Chỉ bỏ khung CHẠM MÉP Ô nằm phần lớn trong một
    khung cùng lớp to hơn, để không xóa nhầm vật nhỏ thật đứng cạnh vật lớn.
    """
    giu = []
    for b in sorted(box, key=lambda b: -b["hinh"].area):
        la_manh = b["lop"] in lop_ap_dung and b["sat_mep"] and any(
            g["lop"] == b["lop"] and b["hinh"].intersection(g["hinh"]).area > nguong * b["hinh"].area for g in giu)
        if not la_manh:
            giu.append(b)
    return giu


def cap_vuot(box, nguong):
    return sum(a["lop"] == b["lop"] and iou(a["hinh"], b["hinh"]) > nguong
               for i, a in enumerate(box) for b in box[i + 1:])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lan", required=True)
    a = ap.parse_args()
    ch = cau_hinh()["yolo"]
    goc = chung.DATA / "yolo" / a.lan
    if (goc / "khung.geojson").exists():
        raise SystemExit(f"{goc / 'khung.geojson'} đã có, script không ghi đè. Chạy lại nhan_dien.py với tên mới.")
    tho, tt = doc_json(goc / "tho.geojson"), doc_json(goc / "nhan_dien.json")
    anh, nguon = mo_anh_lam_viec()
    if nguon["sha256"] != tt["nguon"]["sha256"]:
        raise SystemExit("Khung được nhận diện trên ảnh khác. Chạy lại nhan_dien.py.")
    with anh:
        ve_met = Transformer.from_crs("EPSG:4326", anh.crs, always_xy=True).transform
        box = [{"f": f, "hinh": shapely.transform(shape(f["geometry"]), ve_met, interleaved=False),
                **{k: f["properties"][k] for k in ("lop", "tin_cay", "sat_mep")}} for f in tho["features"]]
        trong = [b for b in box if ti_le_trong_anh(anh, b["hinh"]) >= ch["ti_le_trong_anh"]]
    sau_nms = nms(trong, ch["iou_nms"])
    cuoi = bo_manh(sau_nms, ch["lop_bo_manh"], ch["ti_le_manh"])
    buoc = [{"buoc": t, "tong": len(b), "tung_lop": dict(Counter(x["lop"] for x in b))} for t, b in [
        ("YOLO trả về", box), (f"nằm trong ảnh >= {ch['ti_le_trong_anh']}", trong),
        (f"NMS từng lớp, IoU > {ch['iou_nms']}", sau_nms),
        (f"bỏ mảnh ở mép ô, giao / khung nhỏ > {ch['ti_le_manh']}", cuoi)]]
    con = cap_vuot(cuoi, ch["iou_nms"])
    for b in buoc:
        print(f"{b['buoc']:<48}{b['tong']:>5}  {b['tung_lop']}")
    print(f"Cặp cùng lớp còn IoU > {ch['iou_nms']}: {con}")
    assert con == 0
    ghi_json(goc / "khung.geojson", {"type": "FeatureCollection",
                                     "features": [b["f"] for b in sorted(cuoi, key=lambda b: b["f"]["properties"]["id"])]})
    ghi_json(goc / "loc_box.json", {"nguon": nguon, "tham_so": ch, "cac_buoc": buoc, "cap_con_vuot_nguong": con,
                                    "luu_y": "Số khung sau lọc KHÔNG phải số vật thật, chưa kiểm chứng ngoài ảnh."})
    dat_hien_hanh("yolo", goc / "khung.geojson", nguon, model=tt["model"], conf_toi_thieu=tt["tham_so"]["conf"])
    print("Đã ghi", goc / "khung.geojson")


if __name__ == "__main__":
    main()
