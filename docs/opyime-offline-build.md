# OPYIME 离线版构建

本仓库的离线构建在上游 Tag 上应用一组独立维护的最小补丁，不需要把定制修改逐次合并进上游源码 Tag。

## 固定身份

- Android Application ID：`com.offline.opyime`
- 应用、输入法、键盘及服务显示名称：`OPYIME离线版`
- APK 文件名：`OPYIME离线版-<version>-full-universal.apk`（具体版本、ABI 后缀由 Gradle 决定）
- Kotlin namespace 继续使用 `com.kingzcheung.xime`，不批量改动源码包名或 Manifest 类路径。

## 上游 Tag 构建流程

1. 在本仓库同步上游 CyIME Tag。
2. 打开 GitHub Actions 的 **OPYIME离线版离线构建** 工作流。
3. 在 `tag` 输入框填写要构建的 Tag（例如 `v1.2.3`）。
4. 工作流检出该 Tag，从本仓库 `main` 分支取出 `scripts/opyime/apply-branding.py`，再对检出的上游源码应用补丁。
5. 补丁是幂等的；如果上游改动了关键 Gradle 声明，脚本会报错并停止构建，避免产出身份错误的 APK。

## 补丁范围

- 将 Application ID 设为 `com.offline.opyime`。
- 将资源文件中的产品显示名称统一为 `OPYIME离线版`，并更新 APK 文件名前缀。
- 移除 `MainActivity` 对 `InstallIntegrityWarning()` 的调用，以关闭非官方安装包提示。
- 保留 `InstallIntegrity.kt`、证书摘要白名单及其签名完整性检查逻辑；不修改 `OFFICIAL_CERTS`。

## 签名 Secrets

离线工作流继续使用仓库现有的 GitHub Actions Secrets：`SIGNING_KEY`、`KEY_STORE_PASSWORD`、`ALIAS`、`KEY_PASSWORD`。补丁不包含密钥或密码，也不会输出其值。不要将 `app/keystore.properties` 提交到 Git。

## 安装身份说明

由于 Application ID 已变更，Android 会把 OPYIME 离线版视为独立应用。它可以与官方 CyIME 并存，但不能作为官方包的原位升级。后续升级 OPYIME 时，必须继续使用相同的 Application ID 和兼容的签名密钥；卸载后再安装会丢失该应用本地数据。

离线构建使用 `assembleOffline -PbundleModels=true`，仍按项目的离线版设计移除网络权限，并需要打包完整离线模型。
