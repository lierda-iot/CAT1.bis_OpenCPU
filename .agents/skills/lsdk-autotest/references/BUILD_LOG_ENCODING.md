# 构建日志编码：L2 假失败的来源与处置

> `lsdk-autotest` 的深度资料。结论均来自本机实测（2026-11-02）。

## 结论先行

`run_autotest.py --level artifact` 里两条用例要读构建日志：

| 用例 | 需要从日志里取的东西 | 日志编码不对时 |
| --- | --- | --- |
| `l2_build_end_marker` | `Build end : Time-used N.NNNs` | `fail`（"build log has no marker"） |
| `l2_resource_budget` | `text data bss dec hex filename` 尺寸行 | `skip`（"no size line"） |

两条用例都用 `read_text(encoding="utf-8", errors="replace")` 读文件，而
**UTF-16LE 文件用 UTF-8 + replace 读出来全是夹杂 NUL 的乱码**，正则自然一条都
匹配不上。于是出现最容易误判的组合：**构建其实成功，日志被读废**。

## UTF-16LE 是怎么来的

PowerShell 5.1 里这些写法默认输出 UTF-16LE（`FF FE` BOM）：

- `命令 > 文件`
- `命令 | Out-File -FilePath 文件`
- `命令 | Tee-Object -FilePath 文件`

而 `cmd /c "命令 > 文件 2>&1"` 由 cmd 自己重定向，写的是**单字节**文本。
实测同一命令三种写法的文件头：

| 写法 | 前 4 字节 |
| --- | --- |
| `cmd /c ".\build.bat help > log 2>&1"` | `3D 3D 3D 3D`（`====`，单字节） |
| `cmd /c ".\build.bat help" 2>&1 \| Tee-Object -FilePath log` | `FF FE 3D 00`（UTF-16LE） |
| `cmd /c ".\build.bat help" 2>&1 \| Out-File log` | `FF FE 3D 00`（UTF-16LE） |

## 正确姿势

存日志时把重定向交给 cmd：

```powershell
cmd /c ".\build.bat all PROJECT=<工程> MODEM=<型号> MODEMPKG=<底包> > gccout\build.log 2>&1"
python examples/<工程>/tests/autotest/run_autotest.py --level artifact --build-log gccout\build.log
```

## 已经存成 UTF-16 的日志

不必重新编译，转码后复用（转成无 BOM 的 UTF-8）：

```powershell
$p = "gccout\build.log"
$t = [IO.File]::ReadAllText($p, [Text.Encoding]::Unicode)
[IO.File]::WriteAllText($p, $t, (New-Object Text.UTF8Encoding($false)))
```

## 判定顺序（别跳过）

1. 看日志前 2 字节：`FF FE` → UTF-16LE，先转码再跑测试；
2. 转码后 `l2_build_end_marker` 仍 `fail` → 才是构建真的没跑完；
3. 只有 `l2_resource_budget` `skip` 而其余全 pass → 检查日志里有没有尺寸行
   （`SIZE` 只在链接成功后才有，构建中断就不会有）。

## 相关实测

- 同一份内容：UTF-16LE → `fail`+`skip`、exit 3；UTF-8 → 全 `pass`、exit 0；
- `l2_bin_strings` / `l2_map_symbols` / `l2_boot_gif_payload` 不读构建日志，
  编码问题**只影响上面两条**，所以"大部分 pass + 两条异常"是该坑的典型指纹。
