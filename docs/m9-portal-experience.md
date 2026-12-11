# M9 门户产品化与规模化阅读

M9 暂缓正式权限、增量调度和生产高可用，先解决知识阅读体验与列表规模问题。本版包含：

- DeepWiki 风格的深色知识目录和双栏 Wiki 阅读器；
- 从 SSH URL 派生实际仓库展示名，例如 `.../project-service.git` 显示为 `project-service`；
- 知识仓库、知识文档、跨仓链路、扫描任务和模型调用的服务端分页；
- 总览与状态统计使用全局聚合值，不受当前页大小影响；
- 总览“最近发布”使用独立查询，不再复用知识仓库当前页或搜索结果；
- 知识仓库支持按实际仓库名回车搜索；
- 仓库详情按项目概述、系统架构、核心功能、数据流与存储、外部系统集成组织两级目录；
- 扫描时先按语言无关的知识复杂度计算 4～12 页预算，再由模型在确定性事实索引上动态规划 Wiki 页面，并按页面主题检索相关事实文档；
- 每个页面独立撰写，关键结论引用事实编号与源码位置，内容变化时只重写受影响页面；
- Wiki 正文支持标题、加粗、行内代码、列表、表格和 Mermaid 架构/交互图；
- 知识仓库默认按最近扫描时间倒序，并在仓库卡片显示该时间；
- 总览、知识仓库、仓库详情、动态 Wiki 页面、跨仓链路、扫描任务和模型监控均有独立 URL；
- Mermaid 支持 50%～300% 缩放，并可导出 SVG 或 PNG；源仓库 SSH URL 完整换行显示；
- 存在远程 HTTP、Dubbo/RPC consumer 或消息 producer 事实时，强制保留外部调用页面；
- 后续列表页面默认同时实现服务端分页。

导入文件中的 `name` 仍作为内部稳定别名。M9 不修改已有仓库主键或历史任务，只增加 `display_name`，因此不会破坏 M6 增量缓存和 M8 跨仓关系。

## 1. API 约定

分页参数统一为：

```text
page       从 1 开始
page_size  默认 20，最大 100
```

响应统一包含：

```json
{
  "page": 1,
  "page_size": 20,
  "total": 41,
  "total_pages": 3
}
```

超出最后一页时返回最后一页；空集合固定为第 1/1 页。任务、模型调用和跨仓链路原有 `limit` 参数继续兼容旧脚本，但门户只使用 `page/page_size`。

## 2. 混合 Wiki 生成链路

新链路不是让模型直接阅读整个仓库，而是在 StellaWiki 的解析事实之上增加有限、可缓存的内容编排：

```text
源码解析事实与行号证据
  → 模块/仓库摘要
  → 知识复杂度评估（语言无关，得到 4～12 页预算）
  → wiki-plan（在预算内按仓库实际事实动态规划页面）
  → 每页按 document_kinds 和主题相关性抽取最多 30 份事实文档
  → wiki-page（独立撰写 Markdown、表格、事实引用与 Mermaid）
  → 全部知识文档统一向量化并发布
```

边界与约束：

- 页面规划只允许使用当前快照真实存在的文档类型；解析失败时退回确定性页面模板；
- 页面预算下限为 4、硬上限为 12；模型可以少于预算规划页面，且无事实证据或与既有页面高度重叠的页面会被删除；
- 每页输入最多 16000 字符、输出最多 4800 token，并要求正文不超过 2400 个中文字符；
- Mermaid 仅在事实中至少存在两条有向关系时生成，节点和箭头必须来自扫描事实；
- 页面缓存键同时覆盖页面规划与入选事实文档哈希，相同事实不会重复调用模型；
- `wiki-plan` 只负责导航，不参与关键词或语义检索；旧快照没有 `wiki-plan/wiki-page` 时继续展示原有事实目录。

### 2.1 页面预算的确定规则

不使用代码行数，也不按 Java、Python、前端等语言分别设置阈值。预算只统计 StellaWiki 已解析出的知识文档，从而让同等知识复杂度的多语言仓库得到相同结果：

```text
预算 = 4
     + 主题广度分（0～2）
     + 模块规模分（0～2）
     + 入口与关系分（0～2）
     + 事实总量分（0～2）
最终限制在 4～12 页
```

| 维度 | 0 分 | 1 分 | 2 分 |
|---|---:|---:|---:|
| 主题广度 | 不超过 3 类 | 4 类 | 至少 5 类 |
| 模块数量 | 少于 4 | 4～9 | 至少 10 |
| HTTP/RPC/消息入口 + 关系数量 | 少于 50 | 50～199 | 至少 200 |
| 非摘要事实文档总数 | 少于 100 | 100～499 | 至少 500 |

主题类包括项目概述、架构、调用关系、对外能力、数据与消息、外部集成。预算是允许模型使用的上限，不是凑页数指标：规划后会为每页检索事实，零证据页面直接淘汰；两个页面的文档类型相同且证据集合 Jaccard 重叠度达到 85% 时，只保留一个。

## 3. 模型调用次数

| 场景 | Chat | Embedding | 说明 |
|---|---:|---:|---|
| 打开或刷新门户 | 0 | 0 | 仅查询 PostgreSQL |
| 任一列表翻页 | 0 | 0 | 数据库 `LIMIT/OFFSET` |
| 打开 Wiki 文档或证据 | 0 | 0 | 读取已发布快照 |
| `keyword` 搜索 | 0 | 0 | PostgreSQL 全文/名称检索 |
| `semantic` 搜索一次 | 0 | 1 | 只为查询文本生成向量 |
| `hybrid` 搜索一次 | 0 | 1 | 关键词与语义结果融合 |
| 首次扫描/事实变化后扫描 | 1 次规划 + 最多 12 次页面撰写 | 随发布文档批量生成 | 页面预算为 4～12，按事实哈希增量复用 |

浏览、翻页不会产生模型调用。升级到 `m9-wiki-v4` 后必须重新扫描目标仓库，才会按自适应预算生成动态页面、应用出站调用页面保障和同类页面格式契约；后续提交相同 Commit 仍走 unchanged 复用，事实未变化的增量扫描会复用页面及向量。

## 4. 本机快速验证前端

本版提供只在开发模式启用的演示数据接口，不需要 PostgreSQL、RabbitMQ、Git SSH 或模型服务。生产构建和内网部署不会启用它。

Windows PowerShell 执行：

```powershell
cd C:\Users\16547\Documents\Codex\2026-09-10\w\outputs\StellaWiki\web
npm ci --ignore-scripts
npm run dev:demo
```

默认打开：

```text
http://localhost:3200/
```

如 3200 被占用，可显式指定其他端口：

```powershell
npm run dev:demo -- -p 3201
```

演示模式至少验证：

1. 总览显示 6 条最近发布；
2. 进入知识仓库，输入 `revolution` 并按 Enter，只显示一个仓库；
3. 详情左侧先显示动态 Wiki 页面，再显示可逐项核对的事实索引；
4. 正文能正确显示标题、加粗、编号列表、表格和 Mermaid 图；
5. 任意动态页面切换后，标题、选中项和内容保持一致；
6. 点击侧栏“总览”，最近发布仍显示 6 条，而不是被仓库搜索结果污染。
7. 仓库卡片按最近扫描时间倒序，并显示完整源仓库地址；
8. 打开动态页面后 URL 变为 `/repositories/仓库ID/wiki/章节ID/页面ID`，刷新仍停留在同一页；
9. Mermaid 可缩放并导出 SVG/PNG。

连接真实 API 的本地前端可使用普通开发模式，并设置 API 地址：

```powershell
$env:STELLAWIKI_API_INTERNAL_URL='http://REAL-API-HOST:30800'
npm run dev -- -p 3200
```

不要把内网 Secret、SSH 私钥或模型 API Key 写进 Web 环境变量或演示数据。

## 5. 外网构建与测试

在源码根目录执行：

```bash
cd /mnt/c/Users/16547/Documents/Codex/2026-09-10/w/outputs/StellaWiki

cd backend
PYTHONPATH=src python3 -m unittest discover -s tests -v

cd ../web
npm ci --ignore-scripts
npm run build
cd ..
```

预期：56 项后端测试通过，Next.js production build 通过。

版本为 `0.1.0-test.22`。本版同时修改 API、Worker 和 Web；为保证三类应用版本一致，三个镜像均重新构建。镜像归档使用 `.tar.gz` 外层压缩：

```bash
BACKEND_BASE_IMAGE=stellawiki/stellawiki-api:0.1.0-test.16 \
bash scripts/build/build-and-save-images.sh \
  0.1.0-test.22 \
  stellawiki-app-images-0.1.0-test.22-amd64.tar.gz

bash scripts/build/package-source.sh 0.1.0-test.22

sha256sum -c stellawiki-app-images-0.1.0-test.22-amd64.tar.gz.sha256
sha256sum -c stellawiki-source-0.1.0-test.22.tar.gz.sha256
```

构建完成后的实际大小和 SHA-256 以同目录文件为准：

```text
stellawiki-app-images-0.1.0-test.22-amd64.tar.gz
stellawiki-app-images-0.1.0-test.22-amd64.tar.gz.sha256
stellawiki-source-0.1.0-test.22.tar.gz
stellawiki-source-0.1.0-test.22.tar.gz.sha256
```

精简源码包排除 `node_modules`、`.next`、旧镜像包、运行日志、批次文件和本机 Secret/env。

## 6. 上传制品

把源码包和校验文件同时上传到 `.192` 与 `.193`：

```text
/opt/stellawiki-offline/source/stellawiki-source-0.1.0-test.22.tar.gz
/opt/stellawiki-offline/source/stellawiki-source-0.1.0-test.22.tar.gz.sha256
```

把镜像包和校验文件上传到 `.193`：

```text
/opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.22-amd64.tar.gz
/opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.22-amd64.tar.gz.sha256
```

## 7. `.192` 与 `.193` 更新精简源码

两台服务器分别执行。使用 `\cp -a -f`，避免重复文件逐个询问覆盖：

```bash
install -d -m 0755 /opt/stellawiki-offline/source
cd /opt/stellawiki-offline/source
sha256sum -c stellawiki-source-0.1.0-test.22.tar.gz.sha256

STELLA_STAGE="$(mktemp -d /opt/stellawiki-source.XXXXXX)"
tar -xzf stellawiki-source-0.1.0-test.22.tar.gz -C "$STELLA_STAGE"

test -f "$STELLA_STAGE/StellaWiki/backend/src/stellawiki/pagination.py"
test -f "$STELLA_STAGE/StellaWiki/docs/m9-portal-experience.md"
test -f "$STELLA_STAGE/StellaWiki/web/app/page.tsx"

install -d -m 0755 /opt/stellawiki
\cp -a -f -- "$STELLA_STAGE/StellaWiki/." /opt/stellawiki/
rm -rf -- "$STELLA_STAGE"
```

`.192` 复核本机 Secret；源码包不会包含或覆盖它：

```bash
test -s /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
```

`.193` 复核本机镜像仓库配置：

```bash
test -s /opt/stellawiki/deployment/kubernetes/registry-push.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/registry-push.env
```

## 8. `.193` 导入并推送镜像

```bash
cd /opt/stellawiki
sha256sum -c \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.22-amd64.tar.gz.sha256

bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.22-amd64.tar.gz \
  0.1.0-test.22

bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.22
```

固定镜像前缀：

```text
arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki
```

## 9. `.192` 部署

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.22 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml

kubectl -n stellawiki rollout status deployment/stellawiki-api --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki rollout status deployment/stellawiki-web --timeout=300s

kubectl -n stellawiki get deployment,pod -o wide
kubectl -n stellawiki get deployment \
  -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image
```

三个镜像标签都应为 `0.1.0-test.22`，Worker 仍保持 2 个副本。

## 10. API 分页、动态 Wiki 与搜索验收

在 `.192` 执行：

```bash
API_BASE='http://12.103.47.193:30800/api/v1'

curl -fsS "$API_BASE/repositories?page=1&page_size=5" \
  | /usr/bin/python3 -m json.tool | tee m9-repositories-page1.json

curl -fsS "$API_BASE/repositories?page=2&page_size=5" \
  | /usr/bin/python3 -m json.tool | tee m9-repositories-page2.json

curl -fsS "$API_BASE/tasks?page=1&page_size=5" \
  | /usr/bin/python3 -m json.tool | tee m9-tasks.json

curl -fsS "$API_BASE/model-calls?page=1&page_size=5" \
  | /usr/bin/python3 -m json.tool | tee m9-model-calls.json

curl -fsS "$API_BASE/call-chains?page=1&page_size=5" \
  | /usr/bin/python3 -m json.tool | tee m9-call-chains.json

curl -fsS "$API_BASE/repositories?page=1&page_size=20&q=project-service" \
  | /usr/bin/python3 -m json.tool | tee m9-repositories-search.json
```

自动检查分页元数据和相邻页没有重复仓库：

```bash
/usr/bin/python3 - <<'PY'
import json

p1 = json.load(open('m9-repositories-page1.json', encoding='utf-8'))
p2 = json.load(open('m9-repositories-page2.json', encoding='utf-8'))
for payload in (p1, p2):
    for key in ('page', 'page_size', 'total', 'total_pages'):
        assert key in payload, key
    assert len(payload['repositories']) <= payload['page_size']

ids1 = {row['id'] for row in p1['repositories']}
ids2 = {row['id'] for row in p2['repositories']}
assert ids1.isdisjoint(ids2), (ids1 & ids2)
assert all(row['display_name'] for row in p1['repositories'] + p2['repositories'])
print('PASS repository pagination and display_name')
PY
```

选择已知 SSH URL 为 `.../project-service.git` 的仓库，确认其响应同时保留内部 `name`，并返回：

```json
"display_name": "project-service"
```

知识文档分页示例，其中 `REPOSITORY_ID` 替换为实际值：

```bash
REPOSITORY_ID=1
curl -fsS \
  "$API_BASE/repositories/$REPOSITORY_ID?kind=module-summary&page=1&page_size=10" \
  | /usr/bin/python3 -m json.tool | tee m9-documents.json
```

选择一个已在 M8/M9 验收过、同时包含组件和调用关系的仓库重新提交扫描。由于生成兼容版本升级为 `m9-wiki-v4`，旧 `m8-v2`、`m9-wiki-v1`、`m9-wiki-v2` 或 `m9-wiki-v3` 快照的第一次复测会执行完整扫描；不要用升级前的 unchanged 任务判断本功能。

扫描成功后检查动态目录和页面，其中 `REPOSITORY_ID` 替换为该仓库 ID：

```bash
curl -fsS \
  "$API_BASE/repositories/$REPOSITORY_ID?kind=wiki-page&page=1&page_size=12" \
  | tee m9-wiki-pages.json \
  | /usr/bin/python3 -m json.tool

/usr/bin/python3 - <<'PY'
import json

payload = json.load(open('m9-wiki-pages.json', encoding='utf-8'))
plan = payload.get('wiki_navigation') or {}
sections = plan.get('sections') or []
pages = payload.get('documents') or []
assert 1 <= len(pages) <= 12, len(pages)
assert sections, 'wiki_navigation is empty'
assert all(row.get('stable_key', '').startswith('wiki:') for row in pages)
assert all(row.get('evidence') for row in pages), 'wiki page without source evidence'
print(f'PASS sections={len(sections)} pages={len(pages)}')
PY

curl -fsS "$API_BASE/model-calls?page=1&page_size=100" \
  | /usr/bin/python3 -m json.tool | tee m9-model-calls-after-scan.json
```

模型监控中应看到一次 `wiki-plan` 和 1～12 次 `wiki-page`；实际页数不得超过任务日志中的 `wiki_page_budget`，也不应出现 `module-summary-part`、`module-summary-reduce` 或无限递归式调用。

## 11. 门户人工验收

浏览器打开：

```text
http://12.103.47.193:30080/
```

逐项确认：

1. 知识仓库目录显示 SSH URL 中的实际仓库名，而不是 `m7-large-repo` 等临时别名；
2. 仓库详情为左侧文档导航、右侧正文的双栏布局，正文标题、表格、列表、证据和 Commit 清晰可读；
3. 仓库、文档、跨仓链路、扫描任务和模型调用均有上一页、下一页、总数、当前页和页码输入框；输入页码后按 Enter 或点击“跳转”可直接换页；
4. 单独翻动一个列表时，其他列表不会跳回或重复请求；
5. 总览数量和任务/链路状态总数不会随着当前页大小变成 5 或 20；
6. 窄窗口下双栏自动改为单栏，无水平遮挡；
7. 浏览、翻页后模型调用总数不增加。
8. 仓库搜索只按 Enter 触发，无额外搜索按钮；清除后恢复完整列表；
9. 从仓库详情回到总览，最近发布仍显示多条仓库；
10. 页面目录顶部显示本仓库实际生成的动态页面，下面保留“事实索引”；不存在相应事实的章节不会被硬凑出来；
11. 动态页面包含连贯的二、三级标题、表格、事实编号和源码证据；存在足够关系的页面可正常显示 Mermaid 图；
12. 点击动态目录不同页面时，左侧选中项、右侧标题与内容同步切换；
13. 旧快照没有动态页面时仍能通过事实索引阅读，不出现空白详情；
14. 在组件等超过 12 条的分类中翻页，分页状态栏与页面条目、下一分类之间不存在覆盖或横向溢出。
15. 仓库列表显示最近扫描时间，并按该时间从新到旧排列；
16. 详情中的 SSH URL 完整多行显示，不使用省略号；
17. Mermaid 的放大、缩小、重置、SVG 导出和 PNG 导出均可用；
18. `/repositories/ID` 与 `/repositories/ID/wiki/SECTION/PAGE` 可直接打开，刷新后保持仓库和页面选中状态；
19. 分别复扫已知 Feign caller 与 Dubbo consumer 仓库，两者在存在确定性出站事实时都生成“外部调用与协议集成”页面。
20. 打开历史文档中含 `subgraph '名称'` 或 `A['名称']` 的页面，图表仍能正常渲染；真正无法解析的图只在卡片内显示错误，不在页面顶部出现 Mermaid 红色错误层；
21. 点击“导出 PNG”后浏览器产生 PNG 下载，工具栏显示“PNG 已导出”，控制台不出现 `Tainted canvases may not be exported`；
22. 直接打开深链接及在两个 Wiki 子页面间切换时，不会先闪现“选择一个代码仓库开始阅读”；
23. 同一章节类型的不同仓库采用一致的二级标题顺序和表格列；证据不足时保留章节并明确标注，不允许模型补造内容。

## 12. M9 通过标准

- 后端 56 项测试与 Web production build 通过；
- 五类列表的分页元数据正确，超出页码会收敛到最后一页；
- 仓库显示名能从两种 SSH 地址形式正确派生并去掉 `.git`；
- 历史别名仍保留，已有增量扫描和跨仓关系不受影响；
- 每个新快照包含一个可解析的 `wiki-plan` 和不超过自适应预算（硬上限 12）的有证据 `wiki-page`；
- 页面表格与 Mermaid 能正常渲染，正文无截断，目录与页面一一对应；
- 门户达到可持续阅读的目录/Wiki 体验，并完成人工视觉抽检；
- 浏览与分页不产生任何模型调用；
- `.22` 三个镜像部署成功，Worker 仍为两个副本；
- 精简源码包已同步到 `.192`、`.193`，本机 Secret/env 未被覆盖。
