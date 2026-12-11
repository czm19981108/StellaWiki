# 精简源码交付规范

本轮业务知识四阶段依用户 2026-12-03 的安排：每阶段完成源码与充分本地测试，四阶段修改全部完成后统一构建镜像、精简源码包及相关校验文件，见 [0.1.0-test.26-update.md](0.1.0-test.26-update.md)。下述每阶段打包约定是此前 M6～M9 的历史规则；本轮统一制品仍遵守同版本、精简源码和哈希校验要求。

每个 StellaWiki 阶段发布新镜像标签时，必须同时交付一份同版本精简源码包及 SHA-256 文件，并在该阶段操作文档中写出实际版本号、校验文件名、上传位置和解压命令。源码包用于更新 `.192`、`.193` 的 `/opt/stellawiki`，镜像包用于 `.193` 导入和推送；两者用途不同，不能互相替代。源码包包含阶段文档，最终哈希不能自包含在文档中，因此以配套 `.sha256` 文件为唯一依据。

## 1. 每阶段外网打包

在项目根目录执行，`VERSION` 必须与镜像标签一致：

```bash
cd /path/to/StellaWiki
bash scripts/build/package-source.sh VERSION
sha256sum -c stellawiki-source-VERSION.tar.gz.sha256
tar -tzf stellawiki-source-VERSION.tar.gz | sed -n '1,40p'
```

脚本固定排除：

- `web/node_modules`、`web/.next`；
- `__pycache__`、`*.pyc`；
- 所有应用镜像 tar、旧源码压缩包和校验文件；
- 实际 `stellawiki-secrets.env`、`registry-push.env` 和数据服务 env；
- 内网批次 YAML、运行结果目录和日志。

每次都必须检查压缩包至少包含：

```text
StellaWiki/backend/src/stellawiki/worker.py
StellaWiki/web/app/page.tsx
StellaWiki/scripts/
StellaWiki/deployment/
StellaWiki/docs/
```

## 2. 上传位置

把以下两个文件分别上传到 `.192` 和 `.193`：

```text
/opt/stellawiki-offline/source/stellawiki-source-VERSION.tar.gz
/opt/stellawiki-offline/source/stellawiki-source-VERSION.tar.gz.sha256
```

实际 Secret 只保留在对应内网服务器，不放进源码包，也不要在更新源码时从外网覆盖。

## 3. 两台服务器校验和解压

在 `.192` 和 `.193` 上分别以 root 执行：

```bash
install -d -m 0755 /opt/stellawiki-offline/source
cd /opt/stellawiki-offline/source
sha256sum -c stellawiki-source-VERSION.tar.gz.sha256

STELLA_STAGE="$(mktemp -d /opt/stellawiki-source.XXXXXX)"
tar -xzf stellawiki-source-VERSION.tar.gz -C "$STELLA_STAGE"

test -f "$STELLA_STAGE/StellaWiki/backend/src/stellawiki/worker.py"
test -f "$STELLA_STAGE/StellaWiki/web/app/page.tsx"
test -d "$STELLA_STAGE/StellaWiki/scripts"
test -d "$STELLA_STAGE/StellaWiki/deployment"

install -d -m 0755 /opt/stellawiki
\cp -a -f -- "$STELLA_STAGE/StellaWiki/." /opt/stellawiki/
```

这里显式使用 `\cp -f`，绕过服务器上常见的 `alias cp='cp -i'`，同名源码文件会直接覆盖而不逐个确认。该方式先解压到唯一临时目录并检查结构，再覆盖源码文件；不会删除 `/opt/stellawiki` 中未包含在包内的实际 Secret。不要直接清空 `/opt/stellawiki`，不要用 `yes | cp`，也不要使用没有排除规则的 `rsync --delete`。

## 4. 本机配置复核

在 `.192` 检查部署 Secret：

```bash
test -s /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/stellawiki-secrets.env
```

在 `.193` 检查镜像仓库配置：

```bash
test -s /opt/stellawiki/deployment/kubernetes/registry-push.env
chmod 0600 /opt/stellawiki/deployment/kubernetes/registry-push.env
```

最后在两台机器确认版本阶段脚本存在，再继续镜像导入、推送或部署：

```bash
cd /opt/stellawiki
test -f docs/implementation-plan.md
find scripts -maxdepth 2 -type f -name '*.sh' | sort | tail -20
```

## 5. 阶段发布检查表

后续 M7、M8 及更晚阶段的操作文档必须包含：

1. `bash scripts/build/package-source.sh VERSION`；
2. 当次源码包及配套 `.sha256` 文件名，并通过 `sha256sum -c` 验证；
3. `.192`、`.193` 的上传路径；
4. 两台机器的校验、暂存解压和覆盖命令；
5. `.192` Secret 与 `.193` registry env 的存在性和权限复核；
6. 然后才执行该阶段镜像导入、推送、部署及验收。
