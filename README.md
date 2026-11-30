# direct-run

> macOS 零依赖命令行分流工具：在 **Shadowrocket / Clash / Surge / Mihomo** 开启 **TUN 模式 + Fake-IP DNS** 时，让指定的大流量命令行任务**强制走物理网卡（Wi-Fi / 有线网 `en*`）直出，消耗 0 字节 VPN 流量**，同时完全不影响浏览器和 AI 客户端（Gemini / Claude / Antigravity 等）继续走 VPN 代理。

## 为什么需要它？（为什么 `NO_PROXY='*'` 没用？）

很多 macOS 代理工具（Shadowrocket、Clash Verge、Surge、Mihomo 等）默认启用 **TUN 虚拟网卡（`utun*`）+ Fake-IP DNS（`198.18.0.0/15`）**：

- 当你在终端只设置 `NO_PROXY='*'` 或清空 `HTTP_PROXY` 时，只是绕过了 `127.0.0.1` 的 HTTP 代理端口；
- 系统 DNS 依然返回 `198.18.x.x` Fake-IP，且内核默认路由依然把公网流量导入 `utun*` 虚拟网卡；
- 如果你正在用 **3x / 5x 高倍率节点**（如住宅 IP 节点），一次 `huggingface-cli`、`git clone`、`pip/uv install`、`colab upload/download` 或批量 `codex exec`，就会悄悄烧掉数倍 VPN 流量。

`direct-run` 通过 macOS 内核原生的 **`IP_BOUND_IF`**（`setsockopt(IPPROTO_IP, 25, if_index)`）从底层解决该问题：

```text
浏览器 / Gemini / Claude / Antigravity  ──►  utun* (VPN 代理，完全不受影响)

direct-run <你的命令>
  ├── 启动临时本地代理 127.0.0.1:<随机端口> (支持 HTTP CONNECT / HTTP / SOCKS5)
  ├── 仅给该子进程注入 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY
  ├── DNS 查询用 IP_BOUND_IF 绑定物理网卡直连真实 DNS（自动过滤 198.18.0.0/15 Fake-IP）
  └── TCP 出站用 IP_BOUND_IF 绑定物理网卡（en0/en*）直出 ──► 0 字节 VPN 流量
```

### 核心特性

- **零第三方依赖**：单文件纯 Python 3 标准库（macOS 自带 `python3` 即可运行）。
- **真正 0 字节 VPN 流量**：DNS 和 TCP 均绑定物理网卡，彻底绕过 `utun*` 与 Fake-IP。
- **不改全局系统代理**：只作用于 `direct-run` 启动的子进程，退出即销毁临时端口，不影响其他应用。
- **Fail-Closed 安全护栏**：物理网络连不上目标站点时会直接报错退出，**绝不静默回退到 VPN 偷跑流量**。
- **嵌套复用桥接**：在 `direct-run python3 batch.py` 内部多次调用 `direct-run` 或 `codex` 时，自动复用同一个本地桥接端口，零额外开销。
- **自动识别 Wi-Fi / 有线网卡**：按默认路由表自动挑选活跃物理接口（`en0` / USB-C 网卡等）及其 DHCP DNS。

---

## 适用前提

- **操作系统**：macOS（依赖 Darwin 内核的 `IP_BOUND_IF`）。
- **网络环境**：你当前的物理网络（如校园网、海外网络、或国内镜像站直连）本身能够直连目标站点。如果离开直连网络（例如在家用宽带访问被墙站点），`direct-run` 会直接报错提示，不会偷走 VPN 流量。

---

## 一分钟安装

```bash
git clone https://github.com/litleWY/direct-run.git
cd direct-run
./install.sh
```

可选同时安装常用封装脚本：

```bash
./install.sh --with-codex   # 额外安装 ~/.local/bin/codex，让 Codex CLI 默认走物理网卡直出
./install.sh --with-colab   # 额外安装 ~/.local/bin/colab-direct，让 google-colab-cli 走直出
./install.sh --all          # 全部安装
```

确保 `~/.local/bin` 在 `~/.zshrc` 的 `PATH` 最前面（这样 `--with-codex` 才会优先生效）：

```bash
export PATH="$HOME/.local/bin:$PATH"
```

---

## 快速上手

### 1. 先自检物理网卡直连连通性

```bash
direct-run --check
# 也可以指定任意域名
direct-run --check github.com huggingface.co pypi.org api.openai.com
```

输出示例：

```text
[direct-run] iface=en0 (idx=14) dns=['<DHCP_DNS>', '223.5.5.5', ...]
OK   github.com                               -> 140.82.113.4   :443 (165 ms, via en0)
OK   huggingface.co                           -> 18.165.183.53  :443 (210 ms, via en0)
OK   pypi.org                                 -> 151.101.0.223  :443 (95 ms, via en0)
```

### 2. 日常大流量命令直接加前缀

```bash
# 下载大文件 / 模型权重 / 数据集
direct-run curl -L -o model.bin https://...
direct-run hf download Qwen/Qwen2.5-7B-Instruct
direct-run huggingface-cli download ...

# 代码克隆与包管理
direct-run git clone https://github.com/owner/repo.git
direct-run pip install torch
direct-run uv pip install ...

# 查看本次走了多少直连流量（确认 0 字节 VPN）
direct-run --stats curl -L -o /dev/null https://github.com/
```

### 3. 常用选项与环境变量

| 选项 / 环境变量 | 说明 |
| --- | --- |
| `--check [hosts...]` | 测试物理网卡对目标域名的 DNS + TCP 443 直连连通性 |
| `--stats` / `DIRECT_RUN_STATS=1` | 结束时输出直连上下行流量统计（stderr，不污染 stdout） |
| `-v, --verbose` / `DIRECT_RUN_VERBOSE=1` | 打印每条直连目标与解析后的真实 IP |
| `-i, --iface <enX>` / `DIRECT_IFACE=<enX>` | 手动指定物理网卡（默认自动选带 IPv4 默认路由的活跃 `en*`） |
| `--dns <ip1,ip2>` / `DIRECT_DNS=<ip1,ip2>` | 手动指定直连 DNS 服务器（默认优先网卡 DHCP DNS） |
| `-V, --version` | 显示版本号 |

---

## 进阶用法

### Codex CLI 直连 + 防 `codex exec` 冷启动暴涨

如果你的物理网络（如校园网/海外网）可以直接访问 OpenAI，安装 `./install.sh --with-codex` 后：

- 平时直接运行 `codex`，自动经物理网卡直出（0 VPN 流量）；
- 离开直连网络、临时需要走 VPN 时，加一个环境变量即可切回代理：
  ```bash
  CODEX_USE_VPN=1 codex
  ```
- **批量跑 `codex exec` 的重要省流技巧**：新版 Codex CLI 每次冷启动 `codex exec` 默认会拉取远程插件/应用目录（单次约 **24 MB**）。开启 `CODEX_SLIM_EXEC=1` 后，封装脚本会自动给 `codex exec` 追加 9 个 `--disable` 参数（关闭 `apps` / `plugins` / `remote_plugin` / `plugin_discovery_prefetch` / `plugin_sharing` / `skill_search` / `tool_suggest` / `in_app_updates` / `daemon_auto_start`），把单次流量压到 **~0.9 MB**。
  ```bash
  # 在批处理脚本外层包一层 direct-run，所有并发子进程共享同一个直连桥接
  CODEX_SLIM_EXEC=1 direct-run python3 your_batch_script.py
  ```

### Google Colab CLI (`colab-direct`)

如果你使用 `google-colab-cli` 上传/下载大文件或执行 `colab exec` / `colab ssh`，安装 `./install.sh --with-colab` 后直接用 `colab-direct` 替代 `colab`：

```bash
colab-direct upload -s my-gpu ./dataset.tar.gz /content/dataset.tar.gz
colab-direct download -s my-gpu /content/checkpoint.pt ./checkpoint.pt
```

### Shadowrocket / Surge 配套模块（可选，覆盖桌面 App 与浏览器）

`direct-run` 针对的是命令行进程；如果你还希望**浏览器或桌面 App**（如 ChatGPT / Codex Desktop、GitHub/HF 网页下载）在校园网/直连网络下也不走 VPN，可以直接在 Shadowrocket / Surge 中导入 [`modules/`](modules/) 下的两个可选模块：

- [`modules/Direct-OpenAI.sgmodule`](modules/Direct-OpenAI.sgmodule)：让 OpenAI / ChatGPT 相关域名走 `DIRECT`（不影响 Gemini / Claude）。
- [`modules/Direct-Dev-Downloads.sgmodule`](modules/Direct-Dev-Downloads.sgmodule)：让 GitHub / HuggingFace / PyPI / Google Colab 走 `DIRECT`。

**导入方式**（Shadowrocket / Surge）：
1. 在「配置 → 模块 → 添加模块」中填入本仓库对应 `.sgmodule` 的 Raw 链接，或直接导入本地文件；
2. 离开直连网络（回到普通家庭网）时，在模块列表里一键关闭对应开关即可恢复走 VPN。

---

## 常见问题（FAQ）

<details>
<summary><b>1. 如何验证真的没有走 VPN 流量？</b></summary>

1. 运行 `direct-run --verbose --stats curl -I https://github.com`：可以看到解析出来的是真实公网 IP（不是 `198.18.x.x`），末尾会打印 `direct_down=... MB (0 bytes via VPN)`。
2. 同时打开 Shadowrocket 的「连接/日志」面板，或者在终端对比 `netstat -ib` 里 `utun*` 网卡的收发字节数，下载过程中 `utun*` 几乎无增长。

</details>

<details>
<summary><b>2. 为什么有些自带独立 HTTP 客户端的工具没走 direct-run？</b></summary>

`direct-run` 通过标准环境变量 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` 把子进程流量引到本地直连桥接。绝大多数主流工具（`curl`、`git`、`pip`、`uv`、`python requests/httpx/aiohttp`、`node/undici`、`huggingface-cli`/`hf`、`codex`、`colab`、Go/Rust HTTP 客户端）都默认遵守这些变量。

如果遇到少数忽略代理环境变量的原生二进制工具，可以在 Shadowrocket / Surge 中配合 `modules/` 下的 `DIRECT` 规则模块使用，或确认工具是否需要额外传递 `--proxy "$HTTPS_PROXY"`。

</details>

<details>
<summary><b>3. 离开校园网/直连网络后怎么办？</b></summary>

- `direct-run` 默认 **fail-closed**：物理网络连不上目标时会报错退出，绝不会悄悄走你的 3x/5x 付费 VPN 节点。
- 此时不需要卸载，只要去掉命令前的 `direct-run` 前缀（或给 `codex` 加上 `CODEX_USE_VPN=1`）即可走正常的系统 VPN。

</details>

<details>
<summary><b>4. 如何卸载？</b></summary>

```bash
cd direct-run
./uninstall.sh
```

</details>

---

## 目录结构

```text
direct-run/
├── bin/
│   └── direct-run                       # 核心零依赖 Python 3 脚本
├── wrappers/
│   ├── codex                            # Codex CLI 直连封装（支持 CODEX_USE_VPN / CODEX_SLIM_EXEC）
│   └── colab-direct                     # google-colab-cli 直连封装
├── modules/
│   ├── Direct-OpenAI.sgmodule           # Shadowrocket / Surge 可选模块：OpenAI 直连
│   └── Direct-Dev-Downloads.sgmodule    # Shadowrocket / Surge 可选模块：开发源直连
├── tests/
│   └── test_direct_run.py               # 单元测试（DNS 解析、Fake-IP 过滤、HTTP/CONNECT/SOCKS5 代理）
├── install.sh                           # 一键安装脚本
├── uninstall.sh                         # 一键卸载脚本
└── LICENSE                              # MIT
```

## License

[MIT](LICENSE)
