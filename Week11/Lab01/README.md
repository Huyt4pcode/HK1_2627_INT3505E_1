# Lab 02: Hands-on — Thiết kế Webhook cho Hệ thống Thanh toán (Slide 33)

## Đề bài
Cổng thanh toán cần thông báo cho merchant khi giao dịch chuyển trạng thái (`paid`, `failed`, `refunded`).
- **a)** Viết payload JSON của sự kiện `payment.paid` – chứa những trường nào?
- **b)** Merchant endpoint sập ở lần gửi đầu. Server sẽ làm gì? Merchant nhận cùng sự kiện hai lần thì sao?
- **c)** Đề xuất header xác thực và cơ chế bỏ qua sự kiện đã xử lý.

---

## Câu a: Thiết kế Payload JSON cho sự kiện `payment.paid`
Một webhook payload chuẩn cần tách biệt **siêu dữ liệu sự kiện (event metadata)** dùng để định danh, định tuyến, kiểm tra thứ tự/chống trùng với **dữ liệu nghiệp vụ (resource data)**:

```json
{
  "event_id": "evt_01JEB8K9X2M4N7P8Q9R0S1T2V3",
  "event_type": "payment.paid",
  "api_version": "2026-12-01",
  "created_at": "2026-12-08T13:30:00Z",
  "attempt": 1,
  "data": {
    "payment_id": "pay_8f2a9c10",
    "order_id": "ord_20261208_0091",
    "merchant_id": "mer_vn_42",
    "amount": 500000,
    "currency": "VND",
    "status": "paid",
    "payment_method": "qr_bank_transfer",
    "paid_at": "2026-12-08T13:29:58Z"
  }
}
```
- **`event_id`**: Định danh duy nhất cho *sự kiện* (giữ nguyên qua mọi lần retry — chìa khóa cho deduplication).
- **`event_type`**: Loại sự kiện (`payment.paid`, `payment.failed`, `payment.refunded`) để receiver định tuyến handler.
- **`created_at`**: Mốc thời gian phát sinh sự kiện (ISO-8601 UTC) giúp kiểm tra thứ tự sự kiện (tránh sự kiện đến trễ ghi đè trạng thái mới hơn).
- **`data`**: Snapshot thông tin giao dịch thanh toán (`payment_id`, `order_id`, `amount`, `currency`, `status`, `paid_at`).

---

## Câu b: Xử lý khi Merchant Endpoint sập & khi Merchant nhận trùng sự kiện

### 1. Khi Merchant endpoint sập ở lần gửi đầu (Phía Payment Gateway / Sender)
- Cổng thanh toán ghi nhận lỗi mạng/timeout hoặc mã HTTP `5xx` (`502`, `503`, `504`) / `429` / `408`.
- **Cơ chế Retry với Exponential Backoff + Jitter (Slide 29 & 31):**
  - Đưa sự kiện vào hàng đợi retry, giữ nguyên `event_id`.
  - Tăng dần thời gian chờ giữa các lần thử (ví dụ: `+1s`, `+2s`, `+4s`, `+8s`, `+16s`...) cộng thêm **jitter** (độ trễ ngẫu nhiên) để tránh *thundering herd* làm sập server merchant khi vừa khôi phục.
  - Giới hạn số lần thử tối đa (ví dụ: tối đa 8 lần trong 24 giờ) trước khi chuyển vào **Dead Letter Queue (DLQ)** và cảnh báo cho merchant.
  - Lưu ý: Không retry mù quáng với lỗi cấu hình phía client như `400`, `401`, `404` (trừ một số trường hợp đặc thù theo chính sách).

### 2. Khi Merchant nhận cùng sự kiện hai lần (Phía Merchant / Receiver)
- Vì webhook đảm bảo ngữ nghĩa **at-least-once delivery** (Slide 29), merchant có thể nhận trùng sự kiện (ví dụ lần 1 merchant đã xử lý xong nhưng response `200 OK` bị rớt mạng nên sender gửi lại lần 2).
- Nếu xử lý lại nghiệp vụ, merchant sẽ cộng trùng doanh thu, xuất kho 2 lần hoặc gửi trùng biên lai.
- **Cách xử lý:** Kiểm tra `event_id` trong kho lưu trữ đã xử lý (*Processed Events Store* / DB unique constraint). Nếu `event_id` đã tồn tại $ightarrow$ **bỏ qua logic nghiệp vụ** và trả về ngay `200 OK` để sender dừng retry.

---

## Câu c: Header xác thực & Cơ chế bỏ qua sự kiện đã xử lý

### 1. Header xác thực (HMAC Signature + Timestamp chống Replay Attack)
- Sender ký payload bằng thuật toán **HMAC-SHA256** với `webhook_secret` riêng của merchant, gửi kèm các header:
  - `X-Webhook-Id: evt_01JEB8K9X2M4N7P8Q9R0S1T2V3`
  - `X-Webhook-Timestamp: 1796736600` (Unix timestamp lúc gửi)
  - `X-Webhook-Signature: t=1796736600,v1=5257a869e7ecebeda32affa62cdca3fa51cad7e77a0e56ff536d0ce8e108d8bd`
- **Quy trình xác thực tại Merchant:**
  1. Kiểm tra `X-Webhook-Timestamp` không lệch quá ngưỡng cho phép (ví dụ $\pm 5$ phút) để chống tấn công phát lại (*Replay Attack*).
  2. Tính lại chữ ký `expected_sig = HMAC_SHA256(secret, f"{timestamp}.{raw_body}")`.
  3. So sánh an toàn theo thời gian hằng (`hmac.compare_digest`) để tránh *Timing Attack*. Nếu sai $ightarrow$ trả về `401 Unauthorized`.

### 2. Cơ chế bỏ qua sự kiện đã xử lý (Idempotent Consumer Pattern)
- Tạo bảng `processed_webhook_events(event_id PRIMARY KEY, event_type, processed_at)` trong cùng cơ sở dữ liệu nghiệp vụ của merchant.
- Khi nhận webhook hợp lệ, thực thi trong **1 database transaction**:
  1. Thử `INSERT INTO processed_webhook_events (event_id, ...)` (hoặc `INSERT ... ON CONFLICT DO NOTHING`).
  2. Nếu vi phạm ràng buộc duy nhất (0 dòng được chèn) $ightarrow$ sự kiện đã được xử lý trước đó $ightarrow$ commit và trả ngay `200 OK`.
  3. Nếu chèn thành công $ightarrow$ cập nhật trạng thái đơn hàng `paid`, ghi sổ doanh thu, rồi commit transaction và trả `200 OK`.

---

## Chạy thử Demo Code (Flask)
Thư mục này đi kèm file `webhook_demo.py` mô phỏng đầy đủ luồng **Sender (Retry + Exponential Backoff + Jitter + HMAC)** và **Receiver (Xác thực HMAC + Deduplication theo `event_id`)**:
```bash
pip install flask requests
python webhook_demo.py
```
