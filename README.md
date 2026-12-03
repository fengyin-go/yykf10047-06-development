# 实验记录协作台

实验室人员协同管理实验方案、试剂配制批次和观测记录，按项目归属核对实验结论。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 实验项目 | `project` | 实验项目 | 项目名称、立项日期、研究目标 |
| 实验方案 | `protocol` | 实验方案 | 方案编号、方案版本、适用范围 |
| 试剂配制 | `reagent` | 试剂配制 | 试剂名称、配制日期、批次编号 |
| 样本登记 | `sample` | 样本 | 样本编号、样本类型、采集日期 |
| 观测记录 | `observation` | 观测记录 | 观测时间、观测指标、测量数值 |
| 仪器校准 | `instrument` | 仪器校准 | 仪器名称、校准日期、校准结果 |
| 实验结论 | `conclusion` | 实验结论 | 结论编号、关联方案、结论摘要 |
| 偏差记录 | `deviation` | 偏差记录 | 偏差描述、发现时间、影响评估 |
| 温控日志 | `temperature` | 温控日志 | 记录时间、设定温度、实际温度 |
| 耗材领用 | `consumable` | 耗材领用 | 耗材名称、领用数量、领用日期 |
| 标本制作 | `specimen` | 标本制作 | 标本编号、来源样本、制作方法 |
| 培养监测 | `culture` | 培养监测 | 培养基批号、接种日期、生长状态 |
| 灭菌记录 | `sterilization` | 灭菌记录 | 灭菌方法、灭菌温度、持续时间 |
| 溶液标定 | `solution` | 溶液标定 | 溶液名称、标定日期、标定浓度 |
| 检测方法 | `method` | 检测方法 | 方法编号、方法来源、适用范围 |
| 方法验证 | `validation` | 方法验证 | 验证方法、验证参数、回收率值 |
| 废液处理 | `waste` | 废液处理 | 废液类型、产生日期、处理方式 |
| 安全巡检 | `safety` | 安全巡检 | 巡检日期、巡检区域、隐患描述 |
| 标准物质 | `reference` | 标准物质 | 物质名称、证书编号、定值日期 |
| 同行评审 | `review` | 同行评审 | 评审编号、评审意见、评审日期 |

## 温控覆盖复核

温控日志与样本登记原本没有可复核的保存区间，本模块按样本的**实际交接范围**
（样本`入库时间`—`移出时间`）判定温控覆盖，并把结论同步到样本复核清单。

### 判定口径（TEMP-COVERAGE-V1）

1. 以样本入库至移出的保存区间为准；温控日志按 `日志开始`—`日志结束` 取值。
2. 日志区间先裁剪到保存区间内，再取并集；**交叠片段不重复计入覆盖时长**
   （例：09:00-10:10 与 10:00-10:30 合并为 09:00-10:30，覆盖 90 分钟）。
3. 保存区间内未被覆盖的时间逐段列为**缺段**；缺段显式可辨，存在缺段即判“未通过”，
   且不得作为样本确认的通过依据（`样本确认`动作会被拦截）。
4. 已撤回、与保存区间无交集或区间无效的日志不计入，并在判定结果中说明原因。

### 只增不改的复核保存

- 缺段反馈、反馈事件、补日志事项、事项事件存于独立追加表
  （`coverage_feedback` / `coverage_feedback_events` / `coverage_tasks` /
  `coverage_task_events`），SQLite 触发器禁止任何 UPDATE/DELETE。
- 反馈保存**打开时刻**的判定快照（采用的日志、口径、缺段）；之后补报日志不会改写旧反馈，
  补录前的判断始终可回查。
- `request_id` 幂等：复核回包中断后用同一请求重发，返回同一份反馈与当时采用的日志。
- 签收只追加事件、不改正文，每张反馈仅可签收一次，不能背着签收人改写。

### 补日志事项与补证

- 派事支持两种口径，回执写明待补起点与实际采用日志：
  - `basis=feedback`：按反馈打开时的缺段（补录前，例如从 10:10 起）；
  - `basis=current`：按当前实际未覆盖时间（补录后，例如从 10:30 起）。
- 补证须实际覆盖全部派发缺段，否则拒绝并指出仍缺时间；全部补齐后**另办确认**。
- 事项保留原派发时间、原派发缺段、完成它的补证日志与确认事件，可逐条回查。

### 主要接口（前缀 `/api/coverage`）

| 方法与路径 | 作用 |
| --- | --- |
| `GET /checklist` | 样本复核清单：覆盖结论、缺段、最新反馈、补日志事项 |
| `GET /samples/{id}/evaluation` | 按当前最新日志实时计算覆盖判定 |
| `POST /feedback` | 打开缺段反馈并固化快照（支持 `request_id` 幂等恢复） |
| `POST /feedback/{id}/sign` | 签收反馈（一次性，只追加事件） |
| `GET /feedback`、`GET /feedback/{id}` | 反馈列表与详情（含快照与事件链） |
| `POST /tasks` | 派发补日志事项（`basis` 选择口径） |
| `POST /tasks/{id}/evidence` | 提交补证日志并核对是否覆盖缺段 |
| `POST /tasks/{id}/confirm` | 全部补齐后另办确认 |
| `GET /tasks`、`GET /tasks/{id}` | 事项列表与详情（含回执与事件链） |

前端在侧边栏「温控覆盖复核」页（路由 `/coverage`）操作；温控日志新增
`日志开始/日志结束/入账时间`（入账时间由服务端生成），样本新增 `入库时间/移出时间`。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
