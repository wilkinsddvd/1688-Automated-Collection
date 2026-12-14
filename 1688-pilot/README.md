# 1688 小批量采集试点

在 PyCharm 中使用 `crawler` 解释器。直接运行 `pilot.py`（参数留空）会检查 MySQL 连接和候选商品数量。右键运行 `run_collect.py` 可试采「自粘理线夹」最多 5 条，不需要填写参数。启动商品后台时，在 `pilot.py` 的 Parameters 中填 `serve`，并确认 18765 端口没有运行中的后台实例。

使用普通 Safari 或 Edge 窗口手动登录，确认搜索页后由采集程序读取，在商品后台查看结果，在 FastAPI 的 Swagger 页面复核。采集、查看和复核使用本项目独立数据库 `sourcing1688_pilot`，候选表为 `pilot_candidates`。每轮最多 3 个关键词、最多新增 500 个候选。采集上限大于 20 时，支持在所选浏览器手动翻页后逐页确认。使用前确认账号获准进行页面自动采集。

```bash
cd '/Users/linhao_wang/工作/爬虫/1688-pilot'
conda activate crawler
python -m pip install -r requirements.txt
```

Safari 中启用「开发 → 允许来自 Apple 事件的 JavaScript」。Edge 中启用「视图（View）→ 开发人员（Developer）→ 允许 Apple 活动中的 JavaScript」。启用后回到采集工作台点击「已确认，继续采集」。macOS 首次提示允许控制所选浏览器时，请点「允许」。本项目使用本地 MySQL `127.0.0.1:3306`。首次运行 `python pilot.py init-db` 创建独立数据库和表，账号需有相应的建库和建表权限。启动会读取项目 `.env` 中的 `PILOT_MYSQL_PASSWORD`；未设置才在终端询问。默认账号 `root`，也可用 `PILOT_MYSQL_USER` 指定试点账号。已导出的环境变量优先于 `.env`。可访问 `http://127.0.0.1:18765/health` 核对实际连接的库名和候选数量。

在一个终端启动 `python pilot.py serve`，打开商品后台 `http://127.0.0.1:18765/dashboard`。在另一个终端（同一目录）开始一轮采集：

```bash
python pilot.py collect --max-price 10 --max-moq 20 --exclude 塑料 --limit 100
```

可通过 `--browser edge` 指定 Microsoft Edge，省略时使用 Safari。可以重复传 `--keyword` 指定 1–3 个词；默认用毛毡脚垫、窄缝清洁刷、理线夹。脚本在普通 Safari 或 Edge 窗口打开搜索页。遇到登录跳转时，可以在该窗口手动登录；如果登录后没有回到商品列表，请在同一窗口重新搜索指定关键词。回车确认后，脚本只读取预期的搜索页。如果页面还在登录流程中，会继续等待；检测到访问限制时停止读取。用 `Ctrl+C` 可停止；此前入库的候选会保留。

商品后台支持按名称、采购词和商品编号搜索，以及按复核状态筛选。

在 `/docs` 调用 `GET /candidates` 查看候选；使用 `PUT /candidates/{offer_id}/review` 填入 `decision`、人工确认的 `price`、`moq` 和 `note`。例：`{"decision":"approved","price":"8.50","moq":10,"note":"核对指定 SKU，采购 20 件时单价为 8.50 元，页面显示可下单"}`。搜索展示价和起批量只作为参考：排除词自动筛选，其余商品须核对实际采购量的单价和起批量后才能通过。详情页可访问不等于有货。试点保存主图链接，不下载图片。已经人工复核的记录不会被重复采集覆盖。

接口使用 `{"msg":"成功","data":{},"code":0}`。`/health` 的 `data` 包含库名和记录数；`/candidates` 的 `data` 包含 `items` 和 `total`（每次最多返回 100 条）。失败时 `code` 为 HTTP 状态码。后台 HTML 页面不使用此 JSON 格式。

[1688 官方联盟 Offer 字段](https://open.1688.com/api/data/getModelInfo.json?namespace=com.alibaba.p4p&apiname=alibaba.cps.listOfferPageQuery&type=2&version=1&typeName=alibaba.cps.OpenOfferDTO&_input_charset=UTF-8)：`offerId → offer_id`、`title → title`、`url → url`、`imgUrl → image_url`、`price → card_price`、`quantityBegin → card_moq`。该字段表是官方 API 的结构；本试点只读取浏览器渲染出的可见商品链接、名称、价格和图片，从页面提取的数据可能缺项。展示价格保留区间和「起」字样。候选先入库，详情核验另行更新，缺少价格或图片时保持空值，不虚构商品字段。

## 网页货源工作台

用 PyCharm 的 `crawler` 解释器运行 `pilot.py serve`，访问 <http://127.0.0.1:18765/sourcing>。旧服务须先停止。初次启动会补建工作台表并写入 12 个可编辑品类；删除默认品类后重启不会恢复。默认品类用作 Ozon 搜索起点，关键词与规格可按季节和供应商调整。

| 品类 | 搜索词示例 |
|---|---|
| 家居收纳 | 抽屉分隔板、桌面收纳盒 |
| 清洁工具 | 窄缝清洁刷、超细纤维清洁布 |
| 桌面理线 | 自粘理线夹、魔术贴理线带 |
| 家具保护 | 自粘毛毡家具脚垫、椅脚硅胶保护套 |
| 办公文具 | 文件分类标签贴、桌面笔筒 |
| 手工辅料 | 手工毛毡片、DIY 木质纽扣 |
| 旅行收纳 | 旅行收纳袋、便携鞋袋 |
| 汽车内饰收纳 | 汽车后备箱收纳网袋、车载纸巾收纳挂袋 |
| 宠物清洁配件 | 宠物拾便袋收纳盒、宠物毛发清洁刷 |
| 园艺辅助用品 | 植物固定绑带、园艺植物标签牌 |
| 厨房收纳配件 | 水槽置物挂篮、厨房抹布挂架 |
| 运动收纳配件 | 瑜伽垫收纳绑带、运动鞋收纳袋 |

选择品类和采集浏览器（Safari 或 Microsoft Edge）后点击「开始采集」，服务读取 MySQL 中的配置并用同一个 Python 解释器启动 `run_collect.py`。在新开的普通 Safari 或 Edge 窗口登录；若没有自动回到搜索结果，请在该窗口重新搜索指定关键词。确认商品列表已出现，再回工作台点「已确认，继续采集」。每个关键词都需确认；批量模式逐页确认，当前关键词没有更多结果时选「结束此关键词」。若提前确认，工作台会提示继续等待。单次等待确认超过 10 分钟会结束。点击「停止采集」会保留已提交的记录。通过 `/api/sourcing/status` 每约 1.5 秒从 MySQL 查询本轮已提交的商品和详情状态。启动后工作台恢复最近一轮的入库结果；运行过程的提示和日志保存在当前后台进程中。

### 页面 → Python → MySQL

1688 搜索页是动态渲染的 HTML。采集器读取所选浏览器当前页中有布局的商品详情链接，向上查找只包含同一商品链接的卡片，提取卡片标题、文本和图片候选。没有使用内部接口或读取登录凭据。常见字段对齐如下：

| 页面来源与浏览器返回字段 | Python 清洗 | `pilot_sourcing_items` 字段 |
|---|---|---|
| 详情锚点 `url` | 接受卡片上 `detail.1688.com/offer/<数字>.html` 的 HTTP/HTTPS 链接；只提取编号，入库统一用 HTTPS 并去掉跟踪参数 | `offer_id VARCHAR(20)`、`url VARCHAR(255)` |
| 卡片标题 `title` | 从标题节点、链接标题或图片替代文字取值；缺少可识别标题时跳过 | `title VARCHAR(500)` |
| 图片 `images`（`currentSrc`、`data-src`、`src`） | 选择有效的 HTTPS `alicdn.com` 图片，协议相对链接补 HTTPS | `image_url VARCHAR(2000) NULL` |
| 卡片文本 `text` 的 `¥`/`￥` 字段 | 合并页面拆开的整数和小数（如 `¥ 6 .89` → `6.89`），保留区间和“起”；无法提取时为空 | `card_price VARCHAR(80) NULL` |
| `text` 的“起批量/起订量” | 提取整数和可识别单位，缺失时为空 | `card_moq INT UNSIGNED NULL`、`card_moq_unit VARCHAR(8) NULL` |
| 搜索词、详情访问结果 | 记录实际搜索词；候选先入库，随后核对详情页并更新状态 | `keyword VARCHAR(120)`、`detail_state VARCHAR(24)` |

`pilot_categories` 保存关键词、价格区间、起批上限、排除词和条数上限；`pilot_sourcing_runs` 保存每轮配置快照；`pilot_sourcing_items` 以 `(run_id, offer_id)` 去重并保留原始观测。`pilot_candidates` 继续供商品后台和人工复核使用，按商品编号去重；同一事务写入候选和当轮记录。已入库编号自动跳过，旧记录和人工复核不受影响，重复不计入新增上限。历史批次仍可保留各自的旧快照。批量模式只读商品列表，不逐件打开详情，商品保持待复核。搜索展示价不是 SKU 报价，详情页能打开也不代表有库存。排除词自动标记，其余价格和起批限制在人工复核时判定，避免因展示字段缺失而错筛。

`GET /api/categories` 和 `GET /api/categories/{id}` 读取品类；`POST /api/categories`、`PUT /api/categories/{id}`、`DELETE /api/categories/{id}` 保存或删除。工作台写入接口要求 `X-Pilot-Action: 1` 请求头，仅监听本机。接口响应为 `{"msg":"成功","data":{},"code":0}`，任务状态的 `data` 含 `run`、`items`、`total`。商品列表为零时先查看任务日志，区分浏览器无法打开、页面未确认、找不到可识别卡片和数据库错误；页面结构变更可能需要更新提取规则。
