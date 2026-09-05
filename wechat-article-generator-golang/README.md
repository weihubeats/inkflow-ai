# WeChat Article Generator

从链接生成微信公众号文章的 CLI 工具。支持 GitHub / 博客 / 推特链接，**自动识别来源**，不用区分类型。

## 架构

```
URL → 自动检测来源 → 抓取（GitHub API / HTML） → 清洗结构化内容 → LLM 生成文章 + 标题 → 输出 .md
```

## 配置

项目根目录已有 `config.json`，确认内容正确：

```json
{
  "api_key": "你的 API Key",
  "base_url": "https://token.sensenova.cn/v1",
  "model": "sensenova-6.7-flash-lite",
  "max_tokens": 12000,
  "temperature": 0.7
}
```

兼容 OpenAI / OpenRouter / 阿里云 / DeepSeek，只需改 `api_key`、`base_url`、`model`。

## 使用

**一句话搞定**：输入一个链接，自动识别，生成文章。

```bash
# GitHub 仓库
./wechat-article-generator https://github.com/gitbutlerapp/gitbutler

# 博客文章
./wechat-article-generator https://bell-sw.com/blog/an-overview-of-jdk-26-features/

# 推特（第二个参数粘贴内容）
./wechat-article-generator https://x.com/user/status/123 "推文内容粘贴在这里"
```

完整输出到 `./output/` 目录，文件名自动提取自文章标题。

### 可选参数

```bash
# 不保存，只打印预览
./wechat-article-generator <url> -dry-run

# 指定输出目录
./wechat-article-generator <url> -o ./my-articles

# 指定文章标题（用于文件名）
./wechat-article-generator <url> -title "自定义标题"

# 使用自定义配置文件
./wechat-article-generator <url> -config /path/to/config.json
```

## 输出格式

生成的 `.md` 文件严格参考"小奏技术"公众号文章风格：

- 开头署名、`## ` 分级标题、表格对比、代码块、emoji、`## 总结` + `## 参考`
- 末尾附 8 个可选标题

## 编译

```bash
cd wechat-article-generator-golang
go build -o ./wechat-article-generator ./cmd/
```

编译后是零依赖单文件二进制，直接复制使用。