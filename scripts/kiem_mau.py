"""B5: kiểm độ đúng của bản phân loại bằng điểm ngẫu nhiên do NGƯỜI tự gán nhãn.

Lần 1: python scripts/kiem_mau.py  -> tạo ảnh có dấu thập và mau.csv (cột nhan để trống)
       Mở từng ảnh, nhìn điểm giữa dấu thập, điền nhan = 1 (thực vật), 2 (đất) hoặc 3 (khác).
       Đừng xem bản phân loại trước khi điền.
Lần 2: python scripts/kiem_mau.py  -> chấm: ma trận nhầm lẫn và độ chính xác
Nơi lưu: data/analysis/mau/<8 ký tự SHA-256 của ảnh gốc>/. Đã có mau.csv thì chỉ đọc, không ghi đè.
"""
import argparse
import csv
import math

import cv2
import numpy as np
import rasterio
from rasterio.windows import Window

import chung
from chung import (cac_khoi, cau_hinh, dien_tich_pixel, ghi_json, kenh_rgb, lay_lop, mat_na, mo_anh_lam_viec)
from phan_loai import TEN, luu_jpg

IT_MAU = 10  # dưới số này thì không kết luận riêng cho lớp


def chon_diem(anh, so_diem, seed):
    """Chọn ngẫu nhiên đều trong các pixel hợp lệ, chỉ giữ bảng đếm từng khối trong RAM."""
    khoi = list(cac_khoi(anh.width, anh.height))
    dem = np.array([int(mat_na(anh, window=o).sum()) for o in khoi])
    if dem.sum() < so_diem:
        raise SystemExit(f"Chỉ có {dem.sum()} pixel hợp lệ, không đủ {so_diem} điểm.")
    rng = np.random.default_rng(seed)
    thu_tu = rng.choice(int(dem.sum()), so_diem, replace=False)  # số thứ tự của pixel hợp lệ
    dau = np.concatenate([[0], np.cumsum(dem)])
    diem = {}
    for i, n in enumerate(dem):
        cua_khoi = [t for t in thu_tu if dau[i] <= t < dau[i + 1]]
        if cua_khoi:
            hang, cot = np.nonzero(mat_na(anh, window=khoi[i]))
            for t in cua_khoi:
                diem[int(t)] = (khoi[i].col_off + int(cot[t - dau[i]]), khoi[i].row_off + int(hang[t - dau[i]]))
    return [diem[int(t)] for t in thu_tu]


def tao_mau(anh, nguon, thu_muc, ch):
    thu_muc.mkdir(parents=True, exist_ok=True)
    nua = max(20, round(ch["nua_khung_m"] / dien_tich_pixel(anh.transform) ** 0.5))
    bang = []
    for i, (cot, hang) in enumerate(chon_diem(anh, ch["so_diem"], ch["seed"]), 1):
        o = Window(cot - nua, hang - nua, 2 * nua + 1, 2 * nua + 1)
        rgb = anh.read(kenh_rgb(anh), window=o, boundless=True, fill_value=0)
        hinh = cv2.resize(rgb.transpose(1, 2, 0)[:, :, ::-1], (603, 603), interpolation=cv2.INTER_AREA)
        # Dấu thập hở giữa để không che điểm cần nhìn
        for p, q in [((301, 250), (301, 288)), ((301, 314), (301, 352)), ((250, 301), (288, 301)), ((314, 301), (352, 301))]:
            cv2.line(hinh, p, q, (0, 0, 255), 2)
        luu_jpg(thu_muc / f"mau_{i:03d}.jpg", hinh)
        x, y = anh.transform @ (cot + 0.5, hang + 0.5)
        bang.append([i, f"mau_{i:03d}.jpg", cot, hang, f"{x:.3f}", f"{y:.3f}", ""])
    # mode "x": nếu file đã có thì báo lỗi chứ không bao giờ ghi đè nhãn
    with open(thu_muc / "mau.csv", "x", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["stt", "anh", "cot", "hang", "x", "y", "nhan"])
        w.writerows(bang)
    ghi_json(thu_muc / "thong_tin.json", {"nguon": nguon, "crs": anh.crs.to_string(), **ch})


def wilson(dung, n):
    """Khoảng tin cậy 95% (Wilson) của một tỉ lệ, dùng được khi mẫu nhỏ."""
    if not n:
        return None
    z, p = 1.96, dung / n
    giua, nua = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((giua - nua) / (1 + z * z / n), 4), round((giua + nua) / (1 + z * z / n), 4)]


def cham(dong, may):
    """dong: các hàng CSV; may: mã 1-3 máy gán tại từng hàng. Hàng ma trận = người, cột = máy."""
    sai = sorted({d["nhan"].strip() for d in dong} - {"", "1", "2", "3"})
    if sai:
        raise SystemExit(f"Nhãn không hợp lệ trong mau.csv: {sai}. Chỉ dùng 1, 2, 3 hoặc để trống.")
    bang = np.zeros((3, 3), int)
    for d, m in zip(dong, may):
        if d["nhan"].strip() and m:
            bang[int(d["nhan"]) - 1, m - 1] += 1
    n = int(bang.sum())
    if not n:
        return None
    lop = []
    for i, ten in TEN.items():
        dung, nguoi, doan = (int(x) for x in (bang[i - 1, i - 1], bang[i - 1].sum(), bang[:, i - 1].sum()))
        lop.append({"ma": i, "ten": ten, "mau_nguoi_gan": nguoi, "may_doan": doan, "dung": dung,
                    "tim_dung": round(dung / nguoi, 4) if nguoi else None,
                    "doan_dung": round(dung / doan, 4) if doan else None,
                    "it_mau": nguoi < IT_MAU})
    return {"da_dien": n, "tong_diem": len(dong), "ma_tran": bang.tolist(), "do_chinh_xac": round(np.trace(bang) / n, 4),
            "khoang_95": wilson(int(np.trace(bang)), n), "tung_lop": lop}


def doc_csv(p):
    with open(p, encoding="utf-8-sig", newline="") as f:
        dau = ";" if ";" in f.readline() else ","  # Excel tiếng Việt có thể lưu bằng dấu ;
        f.seek(0)
        return list(csv.DictReader(f, delimiter=dau))


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    anh, nguon = mo_anh_lam_viec()
    thu_muc = chung.DATA / "analysis" / "mau" / nguon["sha256"][:8]
    with anh:
        if not (thu_muc / "mau.csv").exists():
            tao_mau(anh, nguon, thu_muc, cau_hinh()["mau_kiem"])
            print(f"Đã tạo ảnh mẫu và mau.csv trong {thu_muc}.\nCHƯA KIỂM MẪU: người dùng cần tự điền cột nhan.")
            return
    dong = doc_csv(thu_muc / "mau.csv")
    if not any(d["nhan"].strip() for d in dong):
        print(f"CHƯA KIỂM MẪU: cột nhan trong {thu_muc / 'mau.csv'} còn trống.")
        return
    file_pl, muc = lay_lop("phan_loai")
    if muc["nguon_sha256"] != nguon["sha256"]:
        raise SystemExit("Bản phân loại và bộ mẫu không cùng ảnh gốc. Chạy lại phan_loai.py.")
    with rasterio.open(file_pl) as pl:  # cùng lưới với ảnh làm việc nên dùng thẳng cột, hàng
        may = [int(pl.read(1, window=Window(int(d["cot"]), int(d["hang"]), 1, 1))[0, 0]) for d in dong]
    kq = cham(dong, may)
    ghi_json(file_pl.parent / "kiem_mau.json", {"nguon": nguon, **kq})
    print(f"Đã điền {kq['da_dien']}/{kq['tong_diem']} điểm\n\nNgười \\ Máy " + "".join(f"{t:>10}" for t in TEN.values()))
    for t, hang in zip(TEN.values(), kq["ma_tran"]):
        print(f"{t:<12}" + "".join(f"{v:>10}" for v in hang))
    print(f"\nĐộ chính xác chung {kq['do_chinh_xac']:.1%}, khoảng tin cậy 95%: "
          f"{kq['khoang_95'][0]:.1%} đến {kq['khoang_95'][1]:.1%}")
    for x in kq["tung_lop"]:
        print(f"  {x['ten']}: tìm đúng {x['dung']}/{x['mau_nguoi_gan']}, đoán đúng {x['dung']}/{x['may_doan']}"
              + (f"  (dưới {IT_MAU} mẫu, chưa kết luận được cho lớp này)" if x["it_mau"] else ""))


if __name__ == "__main__":
    main()
