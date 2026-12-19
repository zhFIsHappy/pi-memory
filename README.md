# pi-memory

把 Pi 的 handoff 笔记和原始会话连起来，按项目找笔记，并低成本检查笔记有没有写错。只需要 Python 3.9 以上，不用装依赖。

## 安装

```bash
git clone https://github.com/zhFIsHappy/pi-memory.git
cd pi-memory
./install.sh --dry-run   # 先看会改什么
./install.sh
```

会创建配置文件，把 `mem` 链接到 `~/.local/bin`，把两个 skill 链接到 `~/.agents/skills`，并在 `~/.pi/agent/AGENTS.md` 末尾加一句指引。已有的同名文件不会被覆盖。装好后别移动或删除这个文件夹，链接都指向它；更新用 `git pull`。

## 命令

| 命令 | 作用 | 会改笔记吗 |
|---|---|---|
| `mem notes` | 列出当前项目的笔记 | 不会 |
| `mem search 词` | 搜当前项目的会话原文 | 不会 |
| `mem link [--apply]` | 给旧笔记配对会话 | 加 `--apply` 才写，只写唯一匹配 |
| `mem dream [--dry-run] [--session ID]` | 核对笔记，给没有笔记的会话起草 | 不改已有笔记，会新建草稿 |
| `mem apply 报告 --only 1,3` | 把选中的更正追加到笔记末尾 | 会，原文不动 |
| `mem accept 笔记` | 草稿转为正式笔记 | 只改 `status` |

在 Pi 里用 `/skill:handoff` 和 `/skill:dream`。会话文件永远只读。

## 配置 `~/.config/pi-memory/config.json`

- `notes_dir`、`sessions_dir`、`state_dir`：笔记、Pi 会话、进度和报告的位置。前两个文件夹必须已经存在
- `runner`：`claude`（用 Claude Code 的登录）或 `pi`（用 Pi 的登录）
- `claude_command`、`pi_command`：启动命令，写成列表。Pi 需要另一个 Node 版本时：`["env", "PATH=/path/to/node/bin:/usr/bin:/bin", "~/.pi/agent/bin/pi"]`
- `reader`、`judge`：读原文的模型和做判断的模型。`runner` 是 `pi` 时模型名要带 provider，例如 `anthropic/claude-haiku-5-5`
- `chunk_chars`：每次给 reader 多少字符，至少 1000；`audit_every`：每核对几篇抽查一篇，`0` 为关闭

## 搬到另一台电脑

1. 在 Pi 里让 agent 用 bash 运行 `echo "$PI_SESSION_FILE"`，确认不是空的。
2. 已有的 handoff、consolidate skill 先比较，再决定替换还是并存；安装脚本不会覆盖它们。
3. 运行 `./install.sh`，改配置：目录、`runner`、带 provider 的模型名。确认会话内容可以发给这个模型服务。
4. `mem link` 预览，没问题再 `--apply`。
5. 用 `mem dream --session ID` 先跑一个会话，再人工核对 5 篇真实笔记的结果，然后才跑全部。

## 测试

```bash
python3 -m unittest discover -s tests -t .
```

## 第三方

`skills/handoff` 改编自 [mattpocock/skills](https://github.com/mattpocock/skills)（MIT），许可证见 `THIRD_PARTY_LICENSES`。
