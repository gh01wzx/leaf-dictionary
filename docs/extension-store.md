# 把浏览器扩展放进商店（以后要“一键安装”时再做）

浏览器不允许任何程序替你静默安装扩展，本地安装最少要三步（Leaf 会带着做）。放进商店后，换电脑只要点一次“获取”。

## 步骤

1. 用自己的微软账号注册 Edge 扩展开发者（合作伙伴中心，个人免费）。Chrome 应用商店要一次性注册费。Brave、Vivaldi、Opera、Arc 都能从 Chrome 应用商店安装。
2. 运行 `python scripts/build_extension.py`，得到 `build/leaf-extension-<版本>.zip`。它去掉了固定 ID 用的 `key`，商店会给一个新 ID。
3. 上传，可见性选“隐藏”（只有拿到链接的人能装），填下面的文字，提交审核。
4. 通过后，把商店给的 ID 和页面地址填进 `server/browser_link.py` 的 `STORE`，重新打包 Leaf。设置页的按钮会直接打开商店页面。

## Firefox：不上架，只签名

正式版 Firefox 只长期保留 Mozilla 签过名的扩展，没签名的在退出 Firefox 时就没了。签名免费，也不用公开上架：

1. 在 addons.mozilla.org 注册开发者账号。
2. 上传 `python scripts/build_extension.py` 生成的 `build/leaf-extension-firefox-<版本>.zip`，分发方式选“自行分发”（On your own）。
3. 自动检查通过后，下载签好的 `.xpi`，拖进 Firefox 就长期有效。要给别人用，把 `.xpi` 放进 GitHub 的发布页，再把它的地址填进 `STORE['firefox']['page']`，设置页的按钮会直接打开它。

扩展的名字 `leaf@local.leaf.dictionary`（`FIREFOX_ID`）第一次签名后就归这个账号，不要再改。每次升级扩展都要重新签名。

## Safari：还没有做

- 长期安装要加入苹果开发者计划（按年付费），把扩展包进一个签名的 Mac 程序。没有签名的扩展，最多用一天，或到退出 Safari 为止。
- Safari 的扩展只能和包着它的那个程序通信，不能像别的浏览器那样启动 Leaf。所以还要另写一种配对方式，并先弄清 Safari 的扩展能不能访问 `http://127.0.0.1`。

## 商店里填的文字

- 名称：Leaf 英文阅读
- 简介：在网页上双击英文单词，看 Leaf 的中文释义，点“加入生词本”就连同原句一起存下。也能把整篇文章送进 Leaf 阅读器。需要先安装 Leaf。
- 单一用途：在网页上查英文单词，并把词和文章交给本机的 Leaf。
- 权限说明
  - `nativeMessaging`：启动本机的 Leaf，取得连接端口。
  - `storage`：记住开关和不使用的网站。
  - `contextMenus`：右键菜单“用 Leaf 查”和“在 Leaf 里读这一页”。
  - `scripting` 和网站访问权：安装后让已经打开的网页马上能用；用户点“在 Leaf 里读这一页”时读取这一页。
- 隐私：不收集、不上传任何数据。查词、原句和文章只发给本机 `127.0.0.1` 上的 Leaf。
