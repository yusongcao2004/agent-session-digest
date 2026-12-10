# Agent session digest

[English](README.md) · 简体中文 · [Deutsch](README.de.md)

我用这个脚本把本地的 Codex 和 Claude Code 会话整理成私用的 Markdown 摘要。每条记录包含挑选出的 prompt、回复片段、工具调用次数，以及编辑请求里提到的路径。列出的路径也可能来自一次失败的编辑。

## 用示例数据试一试

我在仓库根目录运行这些命令。它们会创建两个合成会话，并把摘要写到 `private-digests` 下。我用 Python 3.9 和 3.14 测试过这个脚本。普通 JSONL 只需要 Python 标准库。

```sh
mkdir -p "private-digests/sample input"
printf '%s\n' '{"type":"response_item","payload":{"type":"message","role":"user","content":"Sample prompt"}}' > "private-digests/sample input/rollout-2000-01-02T00-00-00-demo.jsonl"
printf '%s\n' '{"type":"user","message":{"content":"Sample prompt"}}' > "private-digests/sample input/demo.jsonl"

python3 agent_session_digest.py --tool codex \
  --src "private-digests/sample input/rollout-2000-01-02T00-00-00-demo.jsonl" \
  --out private-digests/codex
python3 agent_session_digest.py --tool claude \
  --src "private-digests/sample input/demo.jsonl" \
  --out private-digests/claude --part-size 100000 --lang de
```

生成的文件在 `private-digests/codex/2000-01_part01.md` 和 `private-digests/claude/claude_part01.md`。

## 读取本地会话

我用 `--src` 选择一个文件、一个会话目录，或者该工具配置目录的一份拷贝。不传它时，会使用该工具的常规目录。

- Codex 的默认目录是 `~/.codex/sessions` 和 `~/.codex/archived_sessions`。脚本会递归读取这两个目录。我把 `--src` 指向它们的上级目录，这样能带上 `session_index.jsonl` 里的标题。单个会话文件或拷贝出来的会话目录也可以单独使用。对于压缩的 `.jsonl.zst` 输入，我需要 `PATH` 里有支持 `--no-pass-through` 的 `zstdcat`。我测试的是 Zstandard 1.5.7。
- Claude Code 的默认目录是 `~/.claude/projects`。脚本读取所选目录下直接存放的 JSONL 文件，以及其下一层项目子目录里的 JSONL 文件。
- 我可以用 `CODEX_HOME` 和 `CLAUDE_CONFIG_DIR` 修改默认的配置目录。

每次运行我都用 `--out` 指定一个新目录。重复使用同一个目录会替换同名的分卷，较早多出来的分卷会留在原处。Codex 按月分组会话，Claude Code 按天排序。`--part-size` 默认是 230000 个 UTF-8 字节，包含头部。每个会话不会被拆开，所以单个很大的条目可能超过目标大小。我用 `--lang en` 或 `--lang de` 设置分卷头部的语言。片段保留原始语言。

## 分享摘要前我检查什么

我把输出保持私有，分享前先审一遍。脚本会遮盖识别出的密钥、凭据字段、常见的电子邮件地址和 home 路径。摘要里仍会保留会话标签、片段和一些文件名。个人信息和不认识的凭据仍可能出现在里面。

脚本会从长会话中抽样 prompt，并跳过系统包装内容、工具结果、Codex 子 agent 会话和 Claude 的 sidechain 记录。对于前两个和最后两个 prompt，如果有的话，它会附上最后一条含文本的 assistant 消息的片段。格式错误的 JSON，以及 Codex 超过 3,000,000 字节或 Claude 超过 4,000,000 字节的单行，会被跳过。目录不可读、标题索引不可读、会话读取失败或解压出错时，退出状态不为零。即便如此，摘要里仍可能包含成功读取的会话。空的输入目录不会生成分卷。

## 运行测试

```sh
python3 -B -m unittest discover -s tests -v
```

测试在临时目录里使用合成会话。当 `zstd` 和 `zstdcat` 都可用时，压缩往返测试会用到它们。
