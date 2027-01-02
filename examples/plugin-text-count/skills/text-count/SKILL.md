---
name: text-count
description: Count characters and lines when the user asks to measure supplied text.
---

Find the assigned tool for `count_text`. Pass only the text the user selected,
preserving whitespace and line endings. Report `characters` and `lines`.
Characters count Unicode code points including line breaks. A trailing line
break does not add an empty line. If the tool is unavailable or fails, say so.
