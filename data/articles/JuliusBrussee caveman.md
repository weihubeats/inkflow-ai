大家好，这里是**小奏技术**，觉得文章不错可以点个赞和关注

😫 还在为AI输出太长买单？  
你有没有试过问个简单报错，AI先唠500字前戏  
一句话能说清的事，偏要写成论文  
这年头，API账单比头发掉得还快  
有个开源插件能让AI像原始人一样说话  
省掉废话，只留干货  

---

🪓 原始人说话方式救星  
`caveman` 是个开源AI编码代理插件  
专为Claude Code、Codex这些工具设计  
核心就一件事：让AI闭嘴少说话  
技术脑子没变小，但嘴巴小多了  

---

📉 API账单刺客退散  
以前你只能手动删AI废话，累得半死  
或者咬牙付高额API费，心疼到跺脚  
`caveman` 直接替你把输出压成原始人风格  
代码、命令、报错一字不差，但字数砍半  
真实数据说话：  
| 任务场景 | 正常输出 | 优化输出 | 节省比例 |  
|----------|----------|----------|----------|  
| React错误边界修复 | 3454 tokens | 456 tokens | 87% |  
| 认证中间件调试 | 704 tokens | 121 tokens | 83% |  
平均输出token直接省掉一大半，这羊毛不薅白不薅  

---

⚡ 30秒装完就能用  
打开终端，根据你的系统跑对应命令  
macOS/Linux/WSL用户直接敲：  
```bash  
curl -fsSL https://raw.githubusercontent.com/JuliusBrussee/caveman/main/install.sh | bash  
```  
Windows PowerShell用户用这个：  
```powershell  
irm https://raw.githubusercontent.com/JuliusBrussee/caveman/main/install.ps1 | iex  
```  
装完30秒搞定，自动适配你电脑上的AI工具  
需要Node 18以上，重跑也安全，放心试  

---

🔍 嘴炮压缩术大揭秘  
`caveman` 干的是啥？  
安装时往AI代理里塞个技能文件  
告诉它：废话全砍掉，只留干货  
但代码、命令、报错必须原封不动  
在Claude Code上，它还会偷偷写个标记文件  
让AI从第一句就开启原始人模式  
更绝的是 `/caveman-compress` 功能  
把记忆文件也压成原始人风  
以后每次会话都省token，省到永久  

---

🚀 赶紧去薅羊毛  
平均输出token直接砍掉65%，这效果谁用谁知道  
赶紧去项目主页瞅瞅：[JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman)  
你遇到过最离谱的AI废话是什么？欢迎评论区聊聊

本文由「小奏技术」整理转发，仅供技术学习参考。