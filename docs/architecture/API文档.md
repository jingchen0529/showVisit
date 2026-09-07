# API 文档

本文档描述后端 FastAPI 提供的所有 HTTP 接口。

## 基础信息

- **Base URL**: `http://127.0.0.1:8756/api`
- **Content-Type**: `application/json`
- **CORS**: 允许 macOS/Linux Tauri 的 `tauri://localhost`、Windows Tauri 的 `http://tauri.localhost` 和 Vite dev server 源

---

## 一、采集管理 (`/crawl`)

### 1.1 开始采集任务

**POST** `/crawl`

启动一个新的采集任务。同时只能有一个任务运行。

**请求体**:
```json
{
  "cities": ["北京", "上海"],
  "keywords": [],
  "category": "",
  "site_id": "",
  "time_range": "",
  "max_pages": 0,
  "headed": true,
  "sources": ["damai", "maoyan", "showstart"]
}
```

`max_pages` 省略、`null` 或 `0` 表示不限制页数；`category` 只在单平台任务生效，`site_id` 和 `time_range` 只用于秀动单平台任务。

**响应** (200 OK) 为完整 `JobRecord`:
```json
{
  "id": "32位任务ID",
  "state": "pending",
  "job": {
    "sources": ["damai", "maoyan", "showstart"],
    "cities": ["北京", "上海"],
    "max_pages": 0,
    "enrich_detail": true
  },
  "result": null,
  "log_count": 1,
  "logs": [{"ts": "...", "level": "INFO", "text": "任务已提交"}]
}
```

**错误响应**:
- `409 Conflict`: 已有任务在运行
  ```json
  {
    "detail": "已有采集任务正在运行，请等待完成或取消后再试"
  }
  ```
- `400 Bad Request`: 参数错误

---

### 1.2 取消采集任务

**POST** `/crawl/{job_id}/cancel`

取消指定采集任务。

**响应** (200 OK):
```json
{
  "cancelled": true,
  "job": {"id": "任务ID", "state": "cancelled"}
}
```

**错误响应**:
- `404 Not Found`: 任务不存在

---

### 1.3 获取任务列表与状态

**GET** `/crawl`

按创建时间倒序返回 `{ "items": [...] }`。列表项包含 `log_count`，但不含 `logs`。

**GET** `/crawl/active`

返回 `{ "active": JobRecord | null }`；活动任务包含 `logs`。

**GET** `/crawl/{job_id}`

返回指定任务的完整记录和 `logs`；不存在返回 `404`。

任务状态为 `pending | running | succeeded | partial | failed | cancelled`。`partial` 表示已有结果入库，但部分来源、城市、分页或详情失败；客户端应保留结果并展示 `result.errors`。

---

## 二、数据查询 (`/shows`)

### 2.1 查询演出列表

**GET** `/shows`

根据筛选条件查询演出数据。

**查询参数**:
- `source` (string, optional): 数据来源 (`damai` | `maoyan` | `showstart`)
- `city` (string, optional): 城市名称
- `category` (string, optional): 分类
- `status` (string, optional): 演出状态
- `keyword` (string, optional): 关键词搜索(标题/场馆)
- `perf_state` (string, optional): `upcoming | ongoing | done | cancelled`
- `date` / `date_from` / `date_to` (string, optional): `YYYY-MM-DD`
- `sort_by`、`descending`: 排序字段与方向
- `limit` (int, default=50, 1–500) / `offset` (int, default=0): 分页

**响应** (200 OK):
```json
{
  "total": 1234,
  "limit": 50,
  "offset": 0,
  "items": [
    {
      "id": "damai:123456",
      "source": "damai",
      "source_id": "123456",
      "title": "《剧院魅影》中文版",
      "category": "音乐剧",
      "venue": {"name": "上海文化广场", "city": "上海"},
      "start_time": "2024-08-15T19:30:00",
      "end_time": "2024-09-30T21:30:00",
      "status": "onsale",
      "url": "https://detail.damai.cn/item.htm?id=123456",
      "crawled_at": "2024-07-27T17:35:12",
      "sessions": [],
      "holiday": "",
      "perf_state": "upcoming"
    }
  ]
}
```

---

### 2.2 获取演出详情

**GET** `/shows/{show_id}`

获取单个演出的完整信息。

**响应** (200 OK):
```json
{
  "id": "damai:123456",
  "source": "damai",
  "source_id": "123456",
  "title": "《剧院魅影》中文版",
  "venue": {"name": "上海文化广场", "city": "上海"}
}
```

其余字段与列表 `items` 中的 Show 结构一致。

**错误响应**:
- `404 Not Found`: 演出不存在

---

### 2.3 更新演出数据

**POST** `/shows/{show_id}/update`

局部更新并返回更新后的完整演出。允许基础字段 `url`、`title`、`subtitle`、`category`、`tags`、`artists`、`status`、`start_time`、`end_time`、`poster_url`、`description`、`extras`；`venue` 可更新 `name`、`city`、`address`、`lat`、`lng`；`price` 可更新 `currency`、`min_price`、`max_price`、`raw`。

`id`、`source`、`source_id`、`crawled_at` 等身份或采集字段不允许修改。未知字段（含嵌套未知字段）返回 `422`，记录不存在返回 `404`。

```json
{
  "title": "修正后的剧名",
  "venue": {"name": "国家大剧院"},
  "price": {"min_price": 180}
}
```

---

### 2.4 安全清除演出数据

**POST** `/data/clear`

采集任务运行时返回 `409`。请求模型禁止未知字段；例如拼错 `scope` 返回 `422`，绝不会回退成整库清除。

**请求体**:
```json
{
  "scope": "selected",
  "ids": "id1,id2"
}
```

- `all`：整库清除；不传 body 时为兼容旧客户端也按 `all` 执行，`deleted` 包含 `shows`、`raw_items`、`crawl_runs`。
- `selected`：只清除 `ids` 中以逗号分隔的记录；无有效 ID 返回 `400`。
- `filtered`：按 `source`、`city`、`category`、`status`、`perf_state`、`keyword`、`date`、`date_from`、`date_to` 清除；没有真正限制范围的筛选时返回 `400`。

**响应** (200 OK):
```json
{
  "success": true,
  "deleted": {"shows": 2, "raw_items": 2}
}
```

---

### 2.5 导出数据

**GET** `/export`

查询参数 `fmt=csv|xlsx`，并支持列表的筛选参数。`ids` 是逗号分隔的 ID；非空时只导出这些记录并忽略其他筛选。

**响应** (200 OK):
- Content-Type: `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` (xlsx)
- Content-Type: `text/csv; charset=utf-8` (csv)
- Content-Disposition: `attachment; filename*=UTF-8''shows.xlsx`

返回文件二进制流。CSV 和 XLSX 均严格使用以下 36 列：

```text
id，序号，城市，原始剧场，规范剧场，场馆综合体，场馆座位数，所在区，
场馆类型\n（新标准），区号，演艺集聚区，原名称，规范剧目名称，演出时间，
年份，月份，季度，日，星期，节假日，演出团体，团体城市，港澳台，
主办方名称，主办方城市，演出大类，演出二级分类，演出三级分类，
演艺之都分类，类型顺序，场次\n（筛选的时候注意0为取消的演出），
状态\n1. 状态为2的信息是对的信息 只是节庆文旅局不想对外，周报数据依旧统计；
2. 状态3是有问题的数据，院团属性，演员，规范价格，url
```

---

## 三、系统设置 (`/settings`)

### 3.1 获取设置

**GET** `/settings`

获取当前系统设置。

**响应** (200 OK):
```json
{
  "bingtuo": {"username": "user@example.com", "has_password": true},
  "theme_color": "#409EFF",
  "fruit_captcha_type": 1358,
  "captcha_mode": "manual"
}
```

设置响应绝不包含 `password` 字段或密码掩码，只通过 `has_password` 表示是否已配置。

---

### 3.2 更新设置

**POST** `/settings`

局部更新系统设置；省略字段时保留当前值。

**请求体**:
```json
{
  "captcha_mode": "auto",
  "bingtuo": {
    "username": "user@example.com",
    "password": "newpassword",
    "clear_password": false
  },
  "fruit_captcha_type": 1358,
  "theme_color": "#67C23A"
}
```

密码省略、`null`、空白字符串、`••••••••`、`********` 或 `******` 时保留旧值。只有 `clear_password=true` 会清除密码，并优先于同一请求的新密码。

**响应** (200 OK):
```json
{
  "success": true,
  "settings": {
    "bingtuo": {"username": "user@example.com", "has_password": true},
    "theme_color": "#67C23A",
    "fruit_captcha_type": 1358,
    "captcha_mode": "auto"
  }
}
```

---

### 3.3 查询冰拓账号状态和余额

**GET** `/settings/bingtuo`

返回 `{"username":"user@example.com","has_password":true}`，不返回密码。

**GET** `/settings/bingtuo/balance`

查询打码平台账号余额。

**响应** (200 OK):
```json
{
  "configured": true,
  "points": 321,
  "error": ""
}
```

未配置完整凭据时返回 `configured=false`；查询失败时 `points=null`，原因放在 `error`。

---

## 四、数据源选项与系统信息

### 4.1 秀动与猫眼城市选项

**GET** `/sources/showstart/options`

返回秀动动态城市与风格，以及猫眼明确支持的城市：

**响应** (200 OK):
```json
{
  "cities": [{"code": "10", "name": "北京", "hot": true, "letter": "B"}],
  "styles": [{"key": "1", "name": "摇滚"}],
  "maoyan_cities": ["北京", "上海"]
}
```

秀动 `cities`/`styles` 来自实时接口并缓存 10 分钟；上游失败返回 `502`。猫眼客户端应从 `maoyan_cities` 选择，未知城市不会被静默改成北京。

---

### 4.2 搜索秀动场地

**GET** `/sources/showstart/sites?keyword=...&city_code=...`

`keyword` 必填，`city_code` 可选。返回 `{"items":[{"id":"1","name":"场地名称","city":"北京"}]}`；上游失败返回 `502`。

---

### 4.3 健康和本地数据状态

**GET** `/health`

返回服务身份、版本、进程和数据库状态。

**GET** `/stats`

返回数据库统计。

**GET** `/facets`

返回来源、城市、分类等筛选项聚合。

**GET** `/cities`

返回已入库城市名称列表。

---

## 五、错误码说明

所有错误响应遵循以下格式:

```json
{
  "detail": "错误描述信息"
}
```

**HTTP 状态码**:
- `200 OK`: 请求成功
- `400 Bad Request`: 请求参数错误
- `404 Not Found`: 资源不存在
- `409 Conflict`: 资源冲突(如任务已在运行)
- `422 Unprocessable Entity`: 请求字段或格式校验失败
- `500 Internal Server Error`: 服务器内部错误
- `502 Bad Gateway`: 数据源上游请求失败

---

## 六、任务日志

任务日志通过 HTTP 任务接口读取，不提供 WebSocket：

- `GET /crawl` 返回 `log_count` 并省略 `logs`；
- `GET /crawl/active` 和 `GET /crawl/{job_id}` 返回完整 `logs`；
- 日志项格式为 `{"ts":"...","level":"INFO","text":"..."}`。

前端按 `log_count` 判断是否需要拉取单任务详情，避免历史列表携带全部日志。

---

## 七、速率限制

- 采集任务: 同时最多 1 个
- 查询接口: 无限制
- 导出接口: 按筛选或指定 ID 读取全部匹配记录

---

## 八、开发调试

### 启动开发服务器

```bash
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8756
```

### API 文档

启动后访问:
- Swagger UI: http://127.0.0.1:8756/docs
- ReDoc: http://127.0.0.1:8756/redoc

---

## 九、客户端示例

### JavaScript (Fetch)

```javascript
// 开始采集
async function startCrawl() {
  const response = await fetch('http://127.0.0.1:8756/api/crawl', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      cities: ['上海'],
      max_pages: 10,
      headed: true,
      sources: ['damai']
    })
  });
  
  if (response.status === 409) {
    alert('已有任务在运行');
    return;
  }
  
  const data = await response.json();
  console.log('任务已启动:', data.id);
}

// 查询演出
async function queryShows() {
  const params = new URLSearchParams({
    city: '上海',
    category: '音乐剧',
    limit: 20,
    offset: 0
  });
  
  const response = await fetch(`http://127.0.0.1:8756/api/shows?${params}`);
  const data = await response.json();
  
  console.log(`共 ${data.total} 条记录`);
  data.items.forEach(show => {
    console.log(`${show.title} - ${show.venue.name}`);
  });
}
```

### Python (httpx)

```python
import httpx

BASE_URL = "http://127.0.0.1:8756/api"

# 开始采集
async def start_crawl():
    async with httpx.AsyncClient() as client:
        response = await client.post(f"{BASE_URL}/crawl", json={
            "cities": ["上海"],
            "max_pages": 10,
            "headed": True,
            "sources": ["damai"]
        })
        
        if response.status_code == 200:
            data = response.json()
            print(f"任务已启动: {data['id']}")
        elif response.status_code == 409:
            print("已有任务在运行")

# 查询演出
async def query_shows():
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{BASE_URL}/shows", params={
            "city": "上海",
            "category": "音乐剧",
            "limit": 20,
            "offset": 0
        })
        
        data = response.json()
        print(f"共 {data['total']} 条记录")
        for show in data['items']:
            print(f"{show['title']} - {show['venue']['name']}")
```
