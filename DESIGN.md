# Semantic Query MCP · 设计规范 / Design guide

## 阅读顺序 / Reading order

先问工单里的问题，再让人看原话，最后给结论。一次只读一种语言。GitHub 首页使用原生链接和折叠区，离线示例可切换语言和工单。<br>
Start with a question, show the exact words, then explain the decision. Keep GitHub controls native. Let readers switch language and ticket in the offline example.

## 颜色 / Color

纸白 Paper #F8F7F2 · 墨黑 Ink #202D2B · 次要文字 Secondary #50615B · 松绿 Pine #155949 用于选择和链接 / selection and links · 暖黄 Wheat #F2D994 只标关键原话 / evidence only · 细线 Rule #CCD3CC。判断用文字说明，颜色不单独传递信息。 / Use words for outcomes, never color alone.

## 字体和间距 / Type and space

标题和引文用本机宋体或 Georgia，正文用系统字体。标题 32–56，原话 24–36，正文 16–18，说明 14，行高分别为 1.2、1.4、1.65 和 1.5。正文最长 64ch。<br>
Use Songti or Georgia for headings and quotes, system text for controls. Work in 8, 16, 24, 32, 48, 64 and 96 px steps. Limit the page to 960 px. Below 720 px stack the reading columns with 16 px side margins.

## 交互 / Controls

同一位置只做一件事。工单为单选列表，选中项加粗并带标记。语言切换保留当前工单。按 Tab 进入，方向键换单，焦点用 3px 松绿外框。<br>
Use native radio buttons for tickets. Preserve selection across language changes. Keep targets at least 44 px tall, with 4 px corners on controls and square reading surfaces. Use a single green action for a primary task, text links for navigation, and no icon-only actions.

悬停加深底色，按下稍暗，过渡 180ms。减少动态效果时直接切换。示例内置三条记录，无需联网或等待。<br>
Use a 180 ms ease-out for hover and press, with no motion under reduced motion. Embedded examples need no loading screen. Show a plain fallback if scripting is off. For future requests, announce progress, disable only duplicate actions and keep the last result visible on failure with a retry link.
