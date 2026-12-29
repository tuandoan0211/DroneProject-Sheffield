"""A1: kiểm ảnh drone, GPS trong EXIF và file GCP. Chỉ đọc nguồn, không sửa gì.

Chạy: python scripts/kiem_dau_vao.py [--zip D:/Downloads/ten.zip]
Ra:   data/analysis/dau_vao/<lần chạy>/bao_cao.json
                                       gcp_<tên ảnh>.jpg   (ảnh xem trước có dấu thập)
                                       so_do.png           (vị trí GCP và tâm ảnh)
                                       gcp_list.txt        (bản sao đúng tên WebODM tự nhận)
      data/nguon_sha256.txt            (tạo lần đầu; các lần sau so lại với nó)
"""
import argparse
import math
import re
import shutil
import statistics
import zipfile
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pyproj import CRS, Transformer

from chung import GOC, cau_hinh, ghi_json, lan_chay, sha256

FILE_HASH = GOC / "data" / "nguon_sha256.txt"


# ---------- Ảnh ----------

def do_thap_phan(bo_ba, huong):
    """(độ, phút, giây) + hướng N/S/E/W -> độ thập phân."""
    do, phut, giay = (float(x) for x in bo_ba)
    gia_tri = do + phut / 60 + giay / 3600
    return -gia_tri if huong in ("S", "W") else gia_tri


def doc_anh(p):
    """Giải mã toàn bộ ảnh (bắt file hỏng) và đọc GPS, độ cao, góc camera."""
    kq = {"ten": p.name, "loi": []}
    try:
        with Image.open(p) as im:
            kq["co"] = list(im.size)
            gps = im.getexif().get_ifd(0x8825)
            im.draft("RGB", (im.width // 8, im.height // 8))  # vẫn đọc hết file, nhưng nhẹ hơn
            im.load()
    except Exception as loi:
        kq["loi"].append(f"không giải mã được: {loi}")
        return kq
    try:
        kq["lat"] = do_thap_phan(gps[2], gps[1])
        kq["lon"] = do_thap_phan(gps[4], gps[3])
        if not (-90 <= kq["lat"] <= 90 and -180 <= kq["lon"] <= 180) or kq["lat"] == kq["lon"] == 0:
            kq["loi"].append("GPS ngoài phạm vi hợp lệ")
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        kq["loi"].append("thiếu GPS trong EXIF")
    dau = p.read_bytes()[:65536].decode("latin-1")  # XMP của DJI nằm ở đầu file
    for ten, khoa in [("cao_tuong_doi_m", "RelativeAltitude"), ("cao_tuyet_doi_m", "AbsoluteAltitude"),
                      ("goc_nghieng", "GimbalPitchDegree"), ("huong", "GimbalYawDegree")]:
        if m := re.search(rf'{khoa}="([+-]?[\d.]+)"', dau):
            kq[ten] = float(m.group(1))
    return kq


# ---------- GCP ----------

def doc_gcp(duong_dan):
    """Trả về (CRS, danh sách quan sát, danh sách dòng lỗi). Cột: X Y Z cột hàng tên_ảnh [nhãn]."""
    dong = duong_dan.read_text(encoding="utf-8-sig").splitlines()
    crs = CRS.from_user_input(dong[0].strip())
    quan_sat, loi = [], []
    for i, d in enumerate(dong[1:], 2):
        if not d.strip() or d.lstrip().startswith("#"):
            continue
        o = d.split()
        try:
            x, y, z, cot, hang = map(float, o[:5])
            quan_sat.append({"dong": i, "xyz": (x, y, z), "cot": cot, "hang": hang, "anh": o[5]})
        except (ValueError, IndexError):
            loi.append(f"dòng {i} sai định dạng: {d!r}")
    return crs, quan_sat, loi


def kiem_gcp(quan_sat, co_anh):
    """Các lỗi có thể thấy ngay: ảnh thiếu, pixel ngoài ảnh, một điểm đánh dấu hai lần."""
    loi = []
    for q in quan_sat:
        if q["anh"] not in co_anh:
            gan = [t for t in co_anh if t.lower() == q["anh"].lower()]
            loi.append(f"dòng {q['dong']}: không có ảnh {q['anh']}" +
                       (f" (có {gan[0]}, khác chữ hoa/thường)" if gan else ""))
            continue
        rong, cao = co_anh[q["anh"]]
        if not (0 <= q["cot"] < rong and 0 <= q["hang"] < cao):
            loi.append(f"dòng {q['dong']}: pixel ({q['cot']}, {q['hang']}) ngoài ảnh {rong}x{cao}")
    for (xyz, anh), n in Counter((q["xyz"], q["anh"]) for q in quan_sat).items():
        if n > 1:
            loi.append(f"điểm {xyz} được đánh dấu {n} lần trên {anh}")
    for (anh, cot, hang), n in Counter((q["anh"], q["cot"], q["hang"]) for q in quan_sat).items():
        if n > 1:
            loi.append(f"{n} điểm cùng một pixel ({cot}, {hang}) trên {anh}")
    return loi


def do_nhat_quan(diem_dat, pixel):
    """Sai lệch (px) khi khớp homography mặt đất -> ảnh.

    Các GCP có cùng Z nên nằm trên một mặt phẳng; ảnh của mặt phẳng là một homography.
    Đánh dấu nhầm điểm thì sai lệch vọt lên. 5 điểm cho 10 phương trình, 8 ẩn: chỉ dư 2,
    nên đây là phép soát nhầm lẫn, KHÔNG phải độ chính xác của GCP.
    """
    goc = diem_dat - diem_dat.mean(axis=0)  # bớt số lớn cho phép tính ổn định
    h, _ = cv2.findHomography(goc, pixel, 0)
    if h is None:
        return None
    doan = cv2.perspectiveTransform(goc[None], h)[0]
    return np.linalg.norm(doan - pixel, axis=1)


# ---------- Hình ----------

def chu(co):
    for ten in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(ten, co)
        except OSError:
            pass
    return ImageFont.load_default(co)


def ve_gcp(p, ds, ten_diem, ra):
    """Ảnh thu nhỏ có đánh số GCP, bên dưới là ô phóng to từng điểm với dấu thập hở giữa."""
    im = Image.open(p).convert("RGB")
    nho = im.resize((1500, round(1500 * im.height / im.width)))
    k = nho.width / im.width
    o, nua = 300, 75  # ô 300 px, cắt 75 px mỗi phía = phóng to 2 lần
    khung = Image.new("RGB", (o * 5, nho.height + (o + 26) * math.ceil(len(ds) / 5)), "white")
    khung.paste(nho)
    ve = ImageDraw.Draw(khung)
    for i, q in enumerate(sorted(ds, key=lambda q: ten_diem[q["xyz"]])):
        ten = ten_diem[q["xyz"]]
        x, y = q["cot"] * k, q["hang"] * k
        ve.ellipse((x - 12, y - 12, x + 12, y + 12), outline="red", width=3)
        ve.text((x + 15, y - 14), ten, fill="yellow", font=chu(24), stroke_width=2, stroke_fill="black")
        c, h = round(q["cot"]), round(q["hang"])
        manh = im.crop((c - nua, h - nua, c + nua, h + nua)).resize((o, o), Image.LANCZOS)
        ox, oy = (i % 5) * o, nho.height + (i // 5) * (o + 26)
        khung.paste(manh, (ox, oy + 26))
        ve.text((ox + 4, oy + 2), f"{ten}  px({q['cot']:.0f}, {q['hang']:.0f})", fill="black", font=chu(17))
        tx, ty = ox + o // 2, oy + 26 + o // 2
        for a, b in [((-60, 0), (-12, 0)), ((12, 0), (60, 0)), ((0, -60), (0, -12)), ((0, 12), (0, 60))]:
            ve.line((tx + a[0], ty + a[1], tx + b[0], ty + b[1]), fill="red", width=2)
    khung.save(ra, quality=88)


def ve_so_do(anh_xy, gcp_xy, anh_co_gcp, crs, ra):
    """Sơ đồ mặt bằng: tâm ảnh theo EXIF, ảnh có đánh dấu GCP, vị trí GCP, thước tỉ lệ."""
    tat = np.array(list(anh_xy.values()) + list(gcp_xy.values()))
    nho, lon = tat.min(axis=0) - 25, tat.max(axis=0) + 25
    k = 1200 / (lon[0] - nho[0])
    cao = round((lon[1] - nho[1]) * k)
    im = Image.new("RGB", (1200, cao + 90), "white")
    ve, f = ImageDraw.Draw(im), chu(17)

    def cho(p):
        return (p[0] - nho[0]) * k, (lon[1] - p[1]) * k + 45  # trục Y bản đồ hướng lên

    for ten, p in anh_xy.items():
        x, y = cho(p)
        mau = "#d9822b" if ten in anh_co_gcp else "#5b7fa6"
        ve.ellipse((x - 4, y - 4, x + 4, y + 4), fill=mau)
    for ten, p in gcp_xy.items():
        x, y = cho(p)
        ve.polygon([(x, y - 11), (x - 9, y + 7), (x + 9, y + 7)], fill="red", outline="black")
        ve.text((x + 12, y - 12), ten, fill="red", font=chu(20))
    ve.text((10, 10), f"Tâm ảnh theo EXIF: xanh. Ảnh có đánh dấu GCP: cam. GCP: tam giác đỏ. {crs}. Bắc ở trên.",
            fill="black", font=f)
    ve.line((20, cao + 62, 20 + 50 * k, cao + 62), fill="black", width=4)
    ve.text((24 + 50 * k, cao + 50), "50 m", fill="black", font=f)
    im.save(ra)


# ---------- Chạy ----------

def kiem_hash(thu_muc):
    """So SHA-256 mọi file nguồn với data/nguon_sha256.txt. Chưa có bảng thì tạo."""
    file = sorted(p for p in thu_muc.rglob("*") if p.is_file())
    with ThreadPoolExecutor(4) as nhom:
        moi = dict(zip([p.relative_to(thu_muc).as_posix() for p in file], nhom.map(sha256, file)))
    if not FILE_HASH.exists():
        FILE_HASH.parent.mkdir(exist_ok=True)
        FILE_HASH.write_text("".join(f"{h}  {t}\n" for t, h in moi.items()), encoding="utf-8", newline="\n")
        return {"so_file": len(moi), "bang": "vừa tạo", "khac": []}
    cu = dict(reversed(d.split("  ", 1)) for d in FILE_HASH.read_text(encoding="utf-8").splitlines())
    return {"so_file": len(moi), "bang": "đã có, đem so",
            "khac": sorted(t for t in cu.keys() | moi.keys() if cu.get(t) != moi.get(t))}


def so_voi_zip(file_zip, thu_muc):
    """So CRC-32 từng file với bản trong ZIP tải về. Trả về danh sách file khác hoặc thiếu."""
    khac = []
    with zipfile.ZipFile(file_zip) as z:
        for m in z.infolist():
            if m.is_dir():
                continue
            p = thu_muc / m.filename.split("/", 1)[-1]
            if not p.exists() or zlib.crc32(p.read_bytes()) != m.CRC:
                khac.append(m.filename)
    return khac


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lan", help="tên lần chạy (mặc định: thời gian)")
    ap.add_argument("--zip", help="so thêm CRC với file ZIP gốc")
    a = ap.parse_args()
    ch = cau_hinh()["nguon"]
    thu_muc = GOC / ch["thu_muc_anh"]
    if not thu_muc.is_dir():
        raise SystemExit(f"Không thấy thư mục nguồn {thu_muc}")

    file_anh = sorted(p for p in thu_muc.iterdir() if p.suffix.lower() in (".jpg", ".jpeg"))
    with ThreadPoolExecutor(4) as nhom:
        anh = list(nhom.map(doc_anh, file_anh))
    canh_bao, loi = [], [f"{x['ten']}: {l}" for x in anh for l in x["loi"]]
    if len(anh) != ch["so_anh_mong_doi"]:
        loi.append(f"Có {len(anh)} ảnh, mong đợi {ch['so_anh_mong_doi']}")
    loi += [f"{x['ten']}: cỡ {x['co']}, mong đợi {ch['co_anh_mong_doi']}"
            for x in anh if x.get("co") and x["co"] != ch["co_anh_mong_doi"]]

    # GCP
    crs, quan_sat, loi_dong = doc_gcp(thu_muc / ch["file_gcp"])
    loi += loi_dong + kiem_gcp(quan_sat, {x["ten"]: x["co"] for x in anh if "co" in x})
    epsg = crs.to_epsg(min_confidence=20)
    ten_crs = f"EPSG:{epsg}" if epsg else crs.to_proj4()
    ten_diem = {xyz: f"G{i}" for i, xyz in enumerate(dict.fromkeys(q["xyz"] for q in quan_sat), 1)}
    doi = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    anh_xy = {x["ten"]: doi.transform(x["lon"], x["lat"]) for x in anh if "lon" in x}
    giua = np.median(np.array(list(anh_xy.values())), axis=0)
    xa = {t: float(np.hypot(*(np.array(p) - giua))) for t, p in anh_xy.items()}
    loi += [f"{t}: GPS cách tâm khu bay {d:.0f} m" for t, d in xa.items() if d > 2000]
    khung = np.array(list(anh_xy.values()))
    diem, theo_anh = [], defaultdict(list)
    for q in quan_sat:
        theo_anh[q["anh"]].append(q)
    for xyz, ten in ten_diem.items():
        trong = bool(np.all(khung.min(axis=0) - 50 <= xyz[:2]) and np.all(xyz[:2] <= khung.max(axis=0) + 50))
        if not trong:
            loi.append(f"{ten} {xyz} nằm ngoài khu bay hơn 50 m")
        lon, lat = doi.transform(xyz[0], xyz[1], direction="INVERSE")
        diem.append({"ten": ten, "x": xyz[0], "y": xyz[1], "z": xyz[2], "lon": lon, "lat": lat,
                     "so_anh": len({q["anh"] for q in quan_sat if q["xyz"] == xyz}),
                     "trong_khu_bay": trong})

    ra = lan_chay("analysis/dau_vao", a.lan)
    khop = {}
    for ten, ds in sorted(theo_anh.items()):
        if not (thu_muc / ten).exists():
            continue
        ve_gcp(thu_muc / ten, ds, ten_diem, ra / f"gcp_{ten.rsplit('.', 1)[0]}.jpg")
        if len(ds) >= 5 and len({q["xyz"][2] for q in ds}) == 1:
            lech = do_nhat_quan(np.array([q["xyz"][:2] for q in ds]), np.array([(q["cot"], q["hang"]) for q in ds]))
            if lech is not None:
                khop[ten] = {"lech_lon_nhat_px": round(float(lech.max()), 2)}
                if lech.max() > 30:
                    canh_bao.append(f"{ten}: đánh dấu GCP lệch {lech.max():.0f} px so với mặt phẳng, có thể nhầm điểm")
    ve_so_do(anh_xy, {ten_diem[x]: x[:2] for x in ten_diem}, set(theo_anh), ten_crs, ra / "so_do.png")
    shutil.copyfile(thu_muc / ch["file_gcp"], ra / "gcp_list.txt")

    # Nhận xét về độ bao phủ, để không nói quá về 5 điểm này
    xy = np.array([x[:2] for x in ten_diem], dtype="float32")
    vung_gcp = float(cv2.contourArea(cv2.convexHull(xy)))
    vung_anh = float(cv2.contourArea(cv2.convexHull(khung.astype("float32"))))
    if len({x[2] for x in ten_diem}) == 1:
        canh_bao.append("Mọi GCP có cùng Z: không kiểm soát được sai lệch độ cao theo địa hình.")
    canh_bao.append(f"GCP chỉ nằm trên {len(theo_anh)}/{len(anh)} ảnh, bao {100 * vung_gcp / vung_anh:.1f}% "
                    "diện tích khu bay (bao lồi tâm ảnh).")

    def dai(khoa):
        v = [x[khoa] for x in anh if khoa in x]
        return {"so_anh": len(v), "nho_nhat": min(v), "trung_vi": statistics.median(v), "lon_nhat": max(v)} if v else None

    bao_cao = {
        "so_anh": len(anh), "giai_ma_duoc": sum("co" in x for x in anh), "co_gps": len(anh_xy),
        "pham_vi_gps": {k: dai(k) for k in ("lon", "lat")},
        "do_cao_va_goc": {k: dai(k) for k in ("cao_tuong_doi_m", "cao_tuyet_doi_m", "goc_nghieng")},
        "gcp": {"crs": ten_crs, "so_diem": len(diem),
                "so_quan_sat": len(quan_sat), "anh": sorted(theo_anh), "diem": diem,
                "dien_tich_bao_loi_m2": round(vung_gcp), "dien_tich_bao_loi_tam_anh_m2": round(vung_anh),
                "soat_homography": khop},
        "hash": kiem_hash(thu_muc),
        "zip_khac": so_voi_zip(a.zip, thu_muc) if a.zip else "không so",
        "loi": loi, "canh_bao": canh_bao, "anh_chi_tiet": anh,
    }
    loi += [f"File nguồn khác bảng SHA-256: {t}" for t in bao_cao["hash"]["khac"]]
    if a.zip:
        loi += [f"File nguồn khác ZIP: {t}" for t in bao_cao["zip_khac"]]
    ghi_json(ra / "bao_cao.json", bao_cao)

    print(f"Ảnh: {len(anh)}, giải mã được {bao_cao['giai_ma_duoc']}, có GPS {len(anh_xy)}")
    print(f"GCP: {len(diem)} điểm, {len(quan_sat)} quan sát trên {len(theo_anh)} ảnh, "
          f"CRS {ten_crs}")
    print("Lệch lớn nhất khi khớp mặt phẳng (px):", {t: k["lech_lon_nhat_px"] for t, k in khop.items()})
    print(f"SHA-256: {bao_cao['hash']['so_file']} file, bảng {bao_cao['hash']['bang']}, "
          f"khác {len(bao_cao['hash']['khac'])}; so ZIP: {bao_cao['zip_khac'] if not a.zip else len(bao_cao['zip_khac'])}")
    for x in canh_bao:
        print("CẢNH BÁO:", x)
    for x in loi:
        print("LỖI:", x)
    print("Đã ghi", ra)
    return 1 if loi else 0


if __name__ == "__main__":
    raise SystemExit(main())
