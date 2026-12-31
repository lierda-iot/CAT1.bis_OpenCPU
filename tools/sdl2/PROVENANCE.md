# SDL2（Windows 模拟器窗口后端）来源记录

本目录只有一个压缩包：模拟器开窗用的 SDL2 头文件、导入库与 `SDL2.dll`。
`sim/tools/fetch_sdl2.py` 在 `sim/third_party/sdl2` 不存在时把它解出来；
解包后的目录是 gitignore 的，不入库。

| 项 | 值 |
| --- | --- |
| 上游 | MSYS2 `mingw-w64-x86_64-SDL2` |
| 版本 | SDL2 2.32.10（MSYS2 包 `2.32.10-1`） |
| 上游包 | `mingw-w64-x86_64-SDL2-2.32.10-1-any.pkg.tar.zst`（1,549,601 B） |
| 来源 URL | https://repo.msys2.org/mingw/mingw64/mingw-w64-x86_64-SDL2-2.32.10-1-any.pkg.tar.zst |
| 上游包 sha256 | `5991afbcfeb2f8b838ab80b2270d713a727199ca392715677a7c1931a0d9ecef` |
| 本目录 zip | `sdl2-2.32.10-1-win64.zip`（2798805 B，2.67 MiB） |
| zip sha256 | `83db6d26cc0531bd6317bbdeb78980477d46b9beab0034dce6cd89e7b9ebe7c3` |
| 文件数 | 99 |
| 打包日期 | 2026-12-23 |
| 许可 | zlib license，原文在 `share/licenses/SDL2/LICENSE.txt`（已随包） |

## 怎么打出来的

1. 下载上表的上游 MSYS2 包（`curl -sL --fail`）；
2. `tar -xf` 解开，取里面的 `mingw64/` 目录；
3. **去掉 `mingw64/` 前缀**，把剩余内容按路径原样打成 zip（deflate，时间戳统一为 2026-12-23 00:00，便于比对）。

解压到 `sim/third_party/sdl2` 后就是上游包该目录的原样内容——
`include/SDL2/SDL.h`、`lib/libSDL2.dll.a`、`bin/SDL2.dll` 三样齐，`sim/tools/build.py` 的
`sdl_available()` 直接认。

## 包里有什么（按顶层目录）

| 目录 | 文件数 | 解包大小 |
| --- | --- | --- |
| `bin/` | 2 | 2.30 MiB |
| `include/` | 79 | 2.31 MiB |
| `lib/` | 16 | 4.60 MiB |
| `share/` | 2 | 0.01 MiB |

`lib/libSDL2.a`（静态库，3.78 MiB）与 `lib/libSDL2_test.a` 模拟器当前用不到，
但整包保留：换链接方式或将来用 cmake/pkgconfig 时不用再补包。

## 怎么更新

- 换版本：重打 zip、改本文件的版本/大小/sha256，同时改 `sim/tools/fetch_sdl2.py` 里的
  `DEFAULT_MSYS_VERSION`（联网兜底用的就是它）；
- 只想校验：`python -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" tools/sdl2/sdl2-2.32.10-1-win64.zip`。

