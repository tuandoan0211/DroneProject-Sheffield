# Sheffield Cross | Bản đồ ảnh drone

## Trình diễn trên Windows

1. Mở Docker Desktop và đợi Docker Engine chạy.
2. Nhấn đúp `start_webgis.bat`. Giữ cửa sổ lệnh mở trong lúc trình diễn.
3. Mở http://localhost:5510 hoặc cổng hiện trong cửa sổ lệnh. TiTiler dùng cổng ưu tiên 8090. Nền OpenStreetMap cần Internet.
4. Chọn Ảnh gốc để xem GCP, YOLO để xem khung và tọa độ, VARI để xem sắc xanh, Lớp phủ để so sánh diện tích. Nhấn Ctrl+C ở cửa sổ lệnh để dừng.

## Các thư mục

| Thư mục | Nội dung |
|---|---|
| data | Ảnh gốc, GCP, báo cáo WebODM, GeoTIFF, COG, nhãn kiểm tra và kết quả. hien_hanh.json chọn các lớp hiển thị. |
| models | best.pt từ dự án Waterbury và thông tin nguồn. Bản đồ đọc kết quả có sẵn. |
| scripts | Kiểm tra đầu vào, xử lý ảnh, chạy YOLO, chuyển tọa độ và lọc khung. |
| webgis | HTML, CSS, JavaScript, Leaflet và công cụ vẽ. |
| bao_cao | Báo cáo dạng notebook, đã lưu sẵn hình và kết quả. |

## Cài đặt trên máy khác

Cần Docker Desktop và Python 3.11. Chạy trong Command Prompt tại thư mục dự án.

```bat
python -m venv C:\venv\sheffield
C:\venv\sheffield\Scripts\python -m pip install -r requirements.txt
docker pull ghcr.io/developmentseed/titiler:latest
start_webgis.bat
```

Nếu dùng môi trường khác, đặt biến SHEFFIELD_PY trỏ đến python.exe. Giữ nguyên thư mục data và models khi sao chép.

## Tái tạo kết quả khi cần

172 ảnh gốc (849 MB) không có trong repo này. Muốn chạy lại từ đầu, tải ảnh từ nguồn bên dưới vào data/anh_goc. Xem bản đồ và kết quả có sẵn thì không cần ảnh gốc.

Ảnh trực giao đã được ghép trong WebODM từ 172 ảnh và gcp_file.txt trong data/anh_goc. Xem data/orthophoto/report.pdf. [Nguồn ảnh Sheffield Cross](https://github.com/pierotofy/drone_dataset_sheffield_cross), giấy phép trong data/anh_goc/LICENSE.

Các lệnh dưới đây tạo kết quả mới và thay đổi lớp đang hiển thị. Chạy trên bản sao, trong môi trường đã kích hoạt. Dùng tên lượt mới nếu đã có thu01.

```bat
python scripts/kiem_dau_vao.py
python scripts/tao_cog.py
python scripts/tinh_vari.py
python scripts/phan_loai.py --nguong 0.02 --exg 35 --ket-cau
python scripts/kiem_mau.py
python scripts/nhan_dien.py --weights models/best.pt --lan thu01
python scripts/loc_box.py --lan thu01
```

57 khung (25 nhà, 32 xe) là dự đoán, chạy ở 15 cm/px. Lớp nhà còn nhầm sân thể thao và bể bơi. Các ngưỡng lọc được chọn trên chính ảnh này. Kết quả phân loại 82/100 dùng lại mẫu chỉnh quy tắc. Cỏ khô dễ bị nhầm thành đất. Chưa kiểm định độc lập độ chính xác trên Sheffield.
