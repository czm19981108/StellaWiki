# M3 Java 试运行解析器：部署与验收

M3 第一版以确定性静态规则解析 Maven/Spring/MyBatis，不执行仓库代码，也不调用大模型。输出保存在扫描任务的 `profile.java_analysis` 中，包括组件、HTTP 接口、分层关系、MyBatis 注解或 Mapper XML SQL、主要数据表及源码行号证据。

当前边界：覆盖常见注解和依赖注入写法；动态代理、反射、运行时路由、跨仓库调用和完整 Java 类型推断暂不在本阶段。M3 使用两个典型 Java 仓库验收：一个包含 Controller、Service、Mapper 和 MyBatis 注解 SQL，另一个包含 Mapper XML。

## 1. 源码自检与完整回归测试

控制节点 `.192` 的系统 Python 不要求安装 StellaWiki 运行依赖。只执行不依赖 PyYAML、asyncpg 等第三方包的 M3 专项测试：

```bash
cd /opt/stellawiki/backend
PYTHONPATH=src python3 -m unittest discover \
  -s tests \
  -p 'test_java*.py' \
  -v
```

应运行 3 项测试并显示 `OK`。这验证 Java 解析器和 M3 报告，不会访问数据库或网络。

完整的 17 项回归测试包含 M2 YAML 导入测试，需要 `PyYAML` 等运行依赖，只在已经安装项目依赖的外网构建环境执行：

```bash
cd /path/to/StellaWiki/backend
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

若完整测试仅有 `ModuleNotFoundError: No module named 'yaml'`，说明当前 Python 没有安装可选运行依赖，并不表示 M3 解析失败。不要为运行这一步临时修改控制节点系统 Python；部署后的 Worker 镜像已经包含并验证了 PyYAML。

也可以直接对本地源码生成 M3 JSON，不需要数据库、RabbitMQ 或模型服务：

```bash
cd /path/to/StellaWiki
python3 scripts/profile_repository.py \
  /path/to/java-repository \
  --output m3-profile.json
python3 -m json.tool m3-profile.json >/dev/null && echo 'M3 JSON valid'
```

不要把包含内部包名、接口、SQL 或表名的 `m3-profile.json` 带出内网。

## 2. 构建并部署新镜像

`0.1.0-test.3` 只支持 Mapper XML，不支持试点仓库实际使用的注解 SQL。外网 amd64 构建机使用新标签 `0.1.0-test.4`：

```bash
cd /path/to/StellaWiki
bash scripts/build/build-and-save-images.sh \
  0.1.0-test.4 \
  stellawiki-app-images-0.1.0-test.4-amd64.tar
sha256sum -c stellawiki-app-images-0.1.0-test.4-amd64.tar.sha256
```

若构建机已有经过验证的 `0.1.0-test.2` 后端镜像，可以复用其中的系统及 Python 依赖，避免源码每次变化都重新下载依赖：

```bash
BACKEND_BASE_IMAGE=stellawiki/stellawiki-api:0.1.0-test.3 \
WEB_BASE_IMAGE=stellawiki/stellawiki-web:0.1.0-test.3 \
  bash scripts/build/build-and-save-images.sh \
  0.1.0-test.4 \
  stellawiki-app-images-0.1.0-test.4-amd64.tar
sha256sum -c stellawiki-app-images-0.1.0-test.4-amd64.tar.sha256
```

只允许复用已经验收、架构相同的 StellaWiki 后端和 Web 镜像；本次前端代码未变化，因此直接复用 `.3` Web 镜像。干净构建机或前端源码发生变化时仍使用前一条完整构建命令。

把 `.tar`、`.tar.sha256` 和同版项目代码送入内网。在工作节点 `.193` 执行：

```bash
cd /opt/stellawiki
bash scripts/k8s/import-stellawiki-images.sh --apply \
  /opt/stellawiki-offline/app/stellawiki-app-images-0.1.0-test.4-amd64.tar \
  0.1.0-test.4
bash scripts/k8s/push-stellawiki-images.sh --apply \
  deployment/kubernetes/registry-push.env \
  0.1.0-test.4
```

当前测试环境固定使用前缀 `arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki`；只有制品库项目迁移时才需要重新记录推送脚本输出。在控制节点 `.192` 执行：

```bash
cd /opt/stellawiki
bash scripts/k8s/deploy-stellawiki.sh --apply \
  'arti.nb.cn:80/public-project/fenjin-situat/213734-stella-wiki' \
  0.1.0-test.4 \
  deployment/kubernetes/stellawiki-secrets.env \
  deployment/kubernetes/stellawiki-app.yaml
kubectl -n stellawiki rollout status deployment/stellawiki-worker --timeout=300s
kubectl -n stellawiki get pods -o wide
```

此前 Git 域名依赖临时 `hostAliases` 修复；部署后必须重新验证：

```bash
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  -o jsonpath='{.items[0].metadata.name}')"
kubectl -n stellawiki exec "$POD_NAME" -- getent hosts dev.nbcb.com
```

如果没有返回 `12.99.223.130`，重新执行 M2 已验证的 Deployment `hostAliases` 补丁并等待 Worker 滚动完成，再继续试扫。

## 3. 提交两个典型 Java 仓库试扫

旧镜像生成的任务不包含完整 M3 注解 SQL 结果，必须在新 Worker 部署后创建新任务。分别准备两个只含一个仓库的文件。

注解型仓库 `m3-java-annotations.yaml`：

```yaml
repositories:
  - name: m3-java-annotations
    ssh_url: ssh://git@dev.nbcb.com:30004/真实组织/注解型仓库.git
```

Mapper XML 型仓库 `m3-java-xml.yaml`：

```yaml
repositories:
  - name: m3-java-xml
    ssh_url: ssh://git@dev.nbcb.com:30004/真实组织/XML型仓库.git
```

分别提交并等待完成：

```bash
cd /opt/stellawiki
bash scripts/m2/01-small-repo.sh m3-java-annotations.yaml
bash scripts/m2/01-small-repo.sh m3-java-xml.yaml
```

分别记下注解型和 XML 型任务输出的 `task=数字`。如果仓库较大，可设置：

```bash
M2_TIMEOUT_SECONDS=1800 \
  bash scripts/m2/01-small-repo.sh m3-java-annotations.yaml
```

## 4. 自动验收及人工抽样

用两个实际任务编号替换 `ANNOTATION_TASK_ID` 和 `XML_TASK_ID`：

```bash
bash scripts/m3/01-java-analysis-check.sh ANNOTATION_TASK_ID annotations
bash scripts/m3/01-java-analysis-check.sh XML_TASK_ID xml
```

脚本要求任务成功、Commit 为 40 位，并且组件、HTTP 接口、关系和 SQL 均非空；每条结果必须有源码路径和起始行号。第一条还要求至少一条 SQL 的证据来自 `.java` 注解，第二条要求至少一条来自 `.xml`。两条都输出 `PASS` 后才满足双仓库自动验收。

查看精简计数：

```bash
POD_NAME="$(kubectl -n stellawiki get pod \
  -l app=stellawiki-worker \
  -o jsonpath='{.items[0].metadata.name}')"
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.java_report --id TASK_ID
```

将完整结果保存在控制节点供人工抽样，不要传到外网：

```bash
kubectl -n stellawiki exec "$POD_NAME" -- \
  python -m stellawiki.java_report --id TASK_ID --json \
  > m3-task-TASK_ID.json
chmod 600 m3-task-TASK_ID.json
```

人工至少抽查：一个 Controller 路由、一个 Controller→Service、一个 Service→Mapper、一条注解 SQL 和一条 Mapper XML SQL 的表名与行号。两个自动脚本通过且抽样与源码一致后，M3 才能标记为试运行验收完成。
