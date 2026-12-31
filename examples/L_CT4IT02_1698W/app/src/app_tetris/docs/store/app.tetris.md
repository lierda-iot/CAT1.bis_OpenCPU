---
id: app.tetris
name: 俄罗斯方块
summary: 方块下落游戏演示。
category: 游戏与演示
tags: 方块, 游戏, 触摸, 计分
publisher: Lierda
---

# 俄罗斯方块

## 玩法
1. 在应用菜单打开“俄罗斯方块”，看到 READY 棋盘、NEXT 预览与 TAP TO START。
2. 轻点或短按 PWRKEY 开始一局；方块按等级间隔自动下落。
3. 游戏中左右滑移动、下滑软降、轻点旋转；PWRKEY 短按旋转，长按 2 秒硬降。
4. 满行消除得分，每 10 行升一级；方块堆到顶部时进入 GAME OVER。
5. GAME OVER 后任意输入回到 READY，再按一次开始新局。

## 预期
未实测（本轮未上板）：应看到 READY 棋盘与 NEXT 预览，开始后方块按等级间隔自动下落，可移动/旋转/软降/硬降、消行计分并升级，顶死显示 GAME OVER；最高分存入具名 NVM 文件 tetris.cfg，重启恢复需上板确认。

## 依赖
编译开关 APP_TETRIS_EN=y（matrix 同时启用 APP_BAJI_EN=y）；需要 360×360 圆屏与触摸，PWRKEY 用于短按旋转和长按 2 秒硬降；最高分保存在 NVM 文件 tetris.cfg，无网络依赖。

## 适合
演示纯逻辑 core 与自绘棋盘的游戏页面、单键与触摸输入；二次开发可调整下落速度、棋盘或扩展暂停、暂存等玩法。

## 备注
规则、渲染与已知限制见 [tetris.md](../tetris.md)；本页运行时会接管 PWRKEY，长按为硬降而不再触发关机。
