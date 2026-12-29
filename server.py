"""Máy chủ web cục bộ. Chạy: python server.py [--cong 5510]

Chỉ phục vụ: các file trong webgis/, /api/trang-thai, và những file JSON/GeoJSON mà
data/hien_hanh.json đang trỏ tới. Không liệt kê thư mục, không cho tải ảnh gốc hay model.
"""
import argparse
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

GOC = Path(__file__).resolve().parent
sys.path.insert(0, str(GOC / "scripts"))
from chung import DATA, cau_hinh, doc_json, kiem_lop, tim_tiff  # noqa: E402

WEB = GOC / "webgis"
LOAI = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
        ".geojson": "application/geo+json", ".png": "image/png", ".svg": "image/svg+xml"}


def bao_cao_dau_vao():
    """Báo cáo A1 mới nhất: vị trí chụp và GCP, có ngay cả khi chưa có ảnh trực giao."""
    ds = sorted((DATA / "analysis" / "dau_vao").glob("*/bao_cao.json"), key=lambda p: p.stat().st_mtime)
    return ds[-1] if ds else None


def trang_thai():
    ch, lop = cau_hinh()["web"], kiem_lop()
    try:
        tiff, cho = tim_tiff().name, ""
    except SystemExit as e:
        tiff, cho = None, str(e)
    khu_bay = None
    if bc := bao_cao_dau_vao():
        b = doc_json(bc)
        khu_bay = {"anh": [[a["lat"], a["lon"], a["ten"]] for a in b["anh_chi_tiet"] if "lat" in a],
                   "gcp": [{k: d[k] for k in ("ten", "lat", "lon", "x", "y", "z", "so_anh")} for d in b["gcp"]["diem"]],
                   "crs_gcp": b["gcp"]["crs"]}
    return {"titiler": f"http://localhost:{os.environ.get('SHEFFIELD_CONG_TITILER') or ch['cong_titiler']}", "du_lieu_thu": DATA != GOC / "data",
            "tiff": tiff, "cho": cho, "lop": lop, "khu_bay": khu_bay}


def file_duoc_phep():
    """Tập file dữ liệu web được đọc, tính lại mỗi lần để theo kịp kết quả mới."""
    return {m[k] for m in kiem_lop().values() for k in ("file", "thong_ke", "thong_tin")
            if k in m and m[k].endswith((".json", ".geojson"))}


class Handler(BaseHTTPRequestHandler):
    def tra(self, ma, loai, noi_dung):
        self.send_response(ma)
        self.send_header("Content-Type", loai + ("; charset=utf-8" if "text" in loai or "json" in loai else ""))
        self.send_header("Content-Length", str(len(noi_dung)))
        self.send_header("Cache-Control", "no-cache")  # luôn hỏi lại, không dùng kết quả cũ
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(noi_dung)

    def do_GET(self):
        duong = unquote(urlsplit(self.path).path)
        try:
            if duong == "/api/trang-thai":
                return self.tra(200, "application/json", json.dumps(trang_thai(), ensure_ascii=False).encode())
            if duong.startswith("/data/"):
                f = DATA / duong[6:] if duong[6:] in file_duoc_phep() else None
            else:
                f = (WEB / (duong.lstrip("/") or "index.html")).resolve()
                f = f if WEB in f.parents and f.suffix in LOAI else None
            if f is None or not f.is_file():
                return self.tra(404, "text/plain", "Không có file này".encode())
            self.tra(200, LOAI.get(f.suffix) or mimetypes.guess_type(f.name)[0], f.read_bytes())
        except ConnectionError:
            pass  # trình duyệt đóng kết nối giữa chừng
        except Exception as e:
            self.log_error("%s", e)
            self.tra(500, "text/plain", f"Lỗi máy chủ: {type(e).__name__}".encode())

    do_HEAD = do_GET

    def log_message(self, dang, *a):
        if len(a) > 1 and str(a[1]).startswith(("4", "5")):  # chỉ in lỗi
            super().log_message(dang, *a)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # Windows mặc định cho hai chương trình chiếm cùng cổng mà không báo


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cong", type=int, default=cau_hinh()["web"]["cong_web"])
    a = ap.parse_args()
    try:
        s = Server(("127.0.0.1", a.cong), Handler)
    except OSError as e:
        raise SystemExit(f"Không mở được cổng {a.cong}, có thể chương trình khác đang dùng: {e}")
    print(f"Sheffield WebGIS: http://localhost:{a.cong}  (Ctrl+C để dừng)\nDữ liệu: {DATA}")
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
