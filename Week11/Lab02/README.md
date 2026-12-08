# Lab 04: Bài tập về nhà — Phân tích API Công khai (Slide 40)

## Yêu cầu đề bài
Phân tích một API công khai thực tế, liệt kê các **API Design Patterns** được áp dụng và chỉ ra ít nhất một **Anti-pattern** (kèm đề xuất cải thiện).

---

## Đối tượng phân tích: **GitHub REST API (v2022-11-28)**

### 1. Các API Design Patterns được GitHub REST API áp dụng

| Nhóm Pattern | Pattern cụ thể | Minh họa thực tế trên GitHub REST API | Đánh giá & Lợi ích |
| :--- | :--- | :--- | :--- |
| **CRUD lõi** | **Standard Methods** | `GET /repos/{owner}/{repo}/issues`<br>`POST /repos/{owner}/{repo}/issues`<br>`DELETE /repos/{owner}/{repo}/assignees` | Ngữ nghĩa HTTP nhất quán, dễ dự đoán trên toàn bộ hệ sinh thái tài nguyên. |
| **CRUD lõi** | **Partial Update (`PATCH`)** | `PATCH /repos/{owner}/{repo}/issues/{issue_number}` với body `{"state": "closed"}` | Chỉ cập nhật đúng trạng thái issue mà không làm mất `title`, `body` hay `labels` như `PUT`. |
| **CRUD lõi** | **Custom Methods** | `POST /repos/{owner}/{repo}/merges`<br>`POST /repos/{owner}/{repo}/issues/{issue_number}/lock` (hoặc `PUT .../lock`) | Diễn đạt các hành động nghiệp vụ đặc thù không thuần CRUD gắn liền với ngữ cảnh tài nguyên. |
| **Truy vấn lớn** | **Filtering & Sorting** | `GET /repos/{owner}/{repo}/issues?state=open&labels=bug&sort=updated&direction=desc` | Thu hẹp tập kết quả bằng query parameters trên một endpoint thay vì tách nhiều endpoint con. |
| **Truy vấn lớn** | **Cursor / Link-based Pagination** | Header phản hồi `Link: <https://api.github.com/...?after=Y3Vyc29y...>; rel="next"` | Tránh tải toàn bộ hàng nghìn issues/commits trong 1 response, giảm tải bộ nhớ và tránh lệch trang trên tập dữ liệu lớn. |
| **Quan hệ** | **Cross References & Nested Resources** | `/repos/{owner}/{repo}/issues/{issue_number}/comments` (lồng nhau cha–con) và trả về `user: {"login": "...", "id": 123}` (nhúng gọn có chọn lọc). | Thể hiện rõ quyền sở hữu cha–con và giảm số lần gọi API phụ để hiển thị tên người tạo. |
| **Quan hệ** | **Association Resource** | `/repos/{owner}/{repo}/collaborators/{username}/permission` | Mô hình hóa quan hệ nhiều–nhiều giữa `User` và `Repository` kèm metadata về quyền (`admin`, `write`, `read`). |
| **Bất đồng bộ** | **Long-Running Operations** | Tạo bản sao lưu migration hoặc trigger workflow dispatch trả về `202 Accepted` kèm URL kiểm tra trạng thái job/run. | Không giữ kết nối HTTP đồng bộ cho các tác vụ chạy nền mất nhiều phút. |
| **Sự kiện & Bền vững** | **Webhooks + HMAC Signature + Delivery ID** | Gửi `POST` sự kiện (`push`, `pull_request`) kèm header `X-GitHub-Delivery` (UUID duy nhất) và `X-Hub-Signature-256`. | Cho phép hệ thống tích hợp (CI/CD) phản ứng thời gian thực, xác thực nguồn gửi và chống xử lý trùng qua `X-GitHub-Delivery`. |

---

### 2. Anti-pattern được phát hiện & Đề xuất cải thiện

#### Anti-pattern 1: Sử dụng động từ / tên hành động trong đường dẫn URL thay vì danh từ tài nguyên hoặc quy ước chuẩn `:action`
- **Ví dụ thực tế trên GitHub REST API:**
  - `POST /repos/{owner}/{repo}/dispatches` hoặc `POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches`
  - `POST /repos/{owner}/{repo}/pulls/{pull_number}/merge` (dùng động từ `/merge` như một sub-resource bằng `PUT /repos/{owner}/{repo}/pulls/{pull_number}/merge`).
- **Vì sao đây là Anti-pattern (Slide 6, 11 & 38):**
  - Theo nguyên tắc thiết kế REST & hướng dẫn của Geewax, đường dẫn URI phải đại diện cho **danh từ (tài nguyên)**, còn hành động được biểu diễn qua HTTP method chuẩn (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`) hoặc quy ước Custom Method tách biệt rõ bằng dấu hai chấm (`:merge`).
  - Việc dùng `PUT .../pulls/{pull_number}/merge` gây nhầm lẫn về ngữ nghĩa: `PUT` vốn dùng để *thay thế toàn bộ biểu diễn* của một tài nguyên, nhưng ở đây lại dùng để kích hoạt một chuyển đổi trạng thái nghiệp vụ phức tạp (gộp nhánh Git, tạo merge commit, đóng PR).
- **Đề xuất cải thiện:**
  - Chuyển sang quy ước **Custom Method** chuẩn hóa: `POST /repos/{owner}/{repo}/pulls/{pull_number}:merge` (kèm header `Idempotency-Key` để đảm bảo an toàn khi retry), giúp tách bạch rõ tài nguyên `pulls/{pull_number}` với hành động `:merge`.

#### Anti-pattern 2 (Bổ sung): Phân cấp đường dẫn lồng nhau quá sâu (Deeply Nested Hierarchies)
- **Ví dụ thực tế:**
  - `GET /repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt_number}/jobs` (sâu tới 5 tầng tài nguyên).
- **Tác hại (Slide 38):**
  - Tăng sự phụ thuộc cứng nhắc vào cấu trúc phân cấp; client bắt buộc phải biết đầy đủ `owner`, `repo`, `run_id`, `attempt_number` mới truy vấn được `jobs` dù `job_id` hoặc `run_id` đã là định danh duy nhất trên toàn hệ thống.
- **Đề xuất cải thiện:**
  - Làm phẳng cấu trúc tài nguyên cho các thực thể có ID toàn cục: `GET /actions/jobs?run_id={run_id}&attempt={attempt_number}` (kết hợp **Filtering**).
