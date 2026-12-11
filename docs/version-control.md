# 版本管理与离线构建约定

GitHub 仓库：`https://github.com/czm19981108/StellaWiki.git`。

- `main` 保存上一个验收通过的版本；初始基线是 `0.1.0-test.31`。
- `DEV` 保存开发中的版本；初始提交是 `0.1.0-test.32`，该版本尚不代表业务验收通过。
- 每个新版本均先在 `DEV` 提交并推送源码，再构建同版本镜像包和源码包。构建成功后创建同名 Git 标签。
- 只有业务验收通过后，才将对应的 `DEV` 提交快进合并到 `main` 并推送。不要因为镜像构建成功而自动更新 `main`。
- 不提交实际 `*.env`、私钥、容器镜像包、源码压缩包、构建缓存或扫描运行产物。实际配置保留在内网服务器。

## 新版本构建

在外网构建机的 StellaWiki Git 工作目录中，先切换到 `DEV`，完成代码、测试、当版更新手册和验证步骤。检查改动后执行：

```bash
git switch DEV
git status --short
git diff --check
cd /path/to/StellaWiki
bash scripts/build/release-version.sh 0.1.0-test.NN
```

脚本检查 `origin`、分支和远端同步状态；暂存源码变更，拒绝常见密钥和构建产物；提交并推送 `DEV`；构建 API、Worker、Web 镜像包及精简源码包；校验两个包的 SHA-256；最后推送版本标签。若构建失败，`DEV` 提交会保留，但不会创建成功版本标签。修复后提交新的改动再重新构建；不要让标签指向失败的制品。

构建后记录脚本输出的完整 Commit、版本、两个归档的 SHA-256 和测试结果。内网部署仍按对应版本的更新操作手册执行，Git 推送本身不会更新内网服务。

## 验收后更新默认分支

先核对业务验收记录和目标 Commit，再从 `main` 执行快进合并；若无法快进，停止并审查差异：

```bash
git fetch origin
git switch main
git pull --ff-only origin main
git merge --ff-only <已验收的DEV提交SHA>
git push origin main
```

没有验收记录时，`main` 继续保留上一版。历史 `.31` 与 `.32` 源码包是初始化 Git 时的来源；`.32` 分支另外补充了本文件、忽略规则和后续构建脚本，这些版本管理文件不在此前生成的 `.32` 离线源码包中。
