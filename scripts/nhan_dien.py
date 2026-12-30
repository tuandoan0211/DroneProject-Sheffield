"""C4: chạy YOLO-OBB trên ảnh trực giao rồi đổi 4 góc khung từ pixel sang kinh, vĩ độ.

Chạy: python scripts/nhan_dien.py --weights models/ten.pt
Ra:   data/yolo/<lần chạy>/tho.geojson (chưa lọc trùng) và nhan_dien.json. Bước sau: loc_box.py
Nguồn gốc model đọc từ file cùng tên đuôi .json (xem README.md).
"""
import argparse
from pathlib import Path

import numpy as np
from affine import Affine
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT

from chung import cau_hinh, doc_json, ghi_json, lan_chay, mo_anh_lam_viec, sha256
from o_anh import DoiToaDo, cat_o, o_sang_anh


def thu_nho(anh, m_moi_px):
    """Ảnh ảo ở độ phân giải thô hơn. Ở 5 cm/px một ô 640 px chỉ rộng 32 m, nhà bị cắt khúc
    và model dễ nhầm. Lưới ảo có affine riêng nên đổi pixel sang GPS vẫn đúng."""
    k = max(1.0, m_moi_px / anh.res[0])
    rong, cao = int(np.ceil(anh.width / k)), int(np.ceil(anh.height / k))
    return WarpedVRT(anh, crs=anh.crs, transform=anh.transform @ Affine.scale(k), width=rong, height=cao,
                     resampling=Resampling.average)


def sat_mep(goc, tt, anh_rong, anh_cao, le=3):
    """Khung chạm mép ô (không phải mép ảnh lớn): có thể chỉ là một khúc của vật bị cắt."""
    x, y = np.asarray(goc)[:, 0], np.asarray(goc)[:, 1]
    return bool((x.min() <= le and tt["cot"] > 0) or (y.min() <= le and tt["hang"] > 0)
                or (x.max() >= tt["rong"] - le and tt["cot"] + tt["rong"] < anh_rong)
                or (y.max() >= tt["cao"] - le and tt["hang"] + tt["cao"] < anh_cao))


def thanh_feature(ma, goc, tt, doi, lop, tin_cay, anh_rong, anh_cao):
    """Một khung trong ô -> một Feature GeoJSON. Trả thêm sai số khứ hồi (px)."""
    px = o_sang_anh(goc, tt)
    gps = doi.sang_gps(px)  # cột 0 là kinh độ, cột 1 là vĩ độ: đúng thứ tự GeoJSON
    sai = float(np.abs(doi.ve_pixel(gps) - px).max())
    dat = doi.sang_dat(px)
    x, y = dat[:, 0] - dat[0, 0], dat[:, 1] - dat[0, 1]
    m2 = abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2
    vong = gps.tolist()
    if np.sum((np.roll(gps[:, 0], -1) - gps[:, 0]) * (np.roll(gps[:, 1], -1) + gps[:, 1])) > 0:
        vong.reverse()  # chuẩn GeoJSON: vòng ngoài ngược chiều kim đồng hồ
    tam = gps.mean(axis=0)
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[*vong, vong[0]]]},
            "properties": {"id": f"K{ma:05d}", "o": tt["ten"], "lop": lop, "tin_cay": round(float(tin_cay), 4),
                           "m2": round(m2, 2), "lon": round(float(tam[0]), 8), "lat": round(float(tam[1]), 8),
                           "sat_mep": sat_mep(goc, tt, anh_rong, anh_cao)}}, sai


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--conf", type=float)
    ap.add_argument("--lan", help="tên lần chạy (mặc định: thời gian)")
    a = ap.parse_args()
    if not Path(a.weights).exists():
        raise SystemExit(f"CHỜ DỮ LIỆU: không thấy model {a.weights}. Xem README.md.")
    anh, nguon = mo_anh_lam_viec()
    from ultralytics import YOLO
    import ultralytics
    ch = cau_hinh()["yolo"]
    conf = ch["conf"] if a.conf is None else a.conf
    ho_so = Path(a.weights).with_suffix(".json")
    model, muc, so_o, sai_lon = YOLO(a.weights), [], 0, 0.0
    with anh, thu_nho(anh, ch["m_moi_px"]) as anh:
        doi = DoiToaDo(anh)
        for tt, hinh, hop_le in cat_o(anh, (0, 0, anh.width, anh.height), ch["canh_o"], ch["buoc"]):
            if not hop_le:
                continue
            so_o += 1
            kq = model.predict(hinh[:, :, ::-1].copy(), imgsz=ch["imgsz"], conf=conf, iou=ch["iou_nms"], verbose=False)[0]
            if kq.obb is None:
                raise SystemExit("Model này không phải OBB.")
            for goc, c, t in zip(kq.obb.xyxyxyxy.cpu().numpy(), kq.obb.cls, kq.obb.conf):
                f, sai = thanh_feature(len(muc) + 1, goc, tt, doi, model.names[int(c)], t, anh.width, anh.height)
                muc.append(f)
                sai_lon = max(sai_lon, sai)
    if sai_lon >= 1:
        raise SystemExit(f"Sai số pixel -> GPS -> pixel là {sai_lon:.2f} px, phải dưới 1 px.")
    ra = lan_chay("yolo", a.lan)
    ghi_json(ra / "tho.geojson", {"type": "FeatureCollection", "features": muc})
    ghi_json(ra / "nhan_dien.json", {
        "nguon": nguon, "model": {"file": Path(a.weights).name, "sha256": sha256(a.weights),
                                  "ho_so": doc_json(ho_so) if ho_so.exists() else "chưa ghi nguồn gốc"},
        "tham_so": {k: ch[k] for k in ("m_moi_px", "canh_o", "buoc", "imgsz", "iou_nms")} | {"conf": conf},
        "so_o": so_o, "so_khung": len(muc), "sai_so_khu_hoi_px": sai_lon, "ultralytics": ultralytics.__version__})
    print(f"{so_o} ô, {len(muc)} khung chưa lọc, sai số khứ hồi lớn nhất {sai_lon:.6f} px\n"
          f"Bước tiếp: python scripts/loc_box.py --lan {ra.name}")


if __name__ == "__main__":
    main()
