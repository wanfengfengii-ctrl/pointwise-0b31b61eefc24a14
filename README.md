# 社区工艺馆双面展签

文案员按实际格窗编写展签。校样员确认逐格占宽后签出固定稿。牌务员闭馆时装牌并实读核对，值班员开馆选定整面。访客读的是牌机实际选中的面，交班员可按场号查回当场展示的格文和备牌出处。

## 运行

需要 Python 3.11 和标准库。分别在项目根目录启动两端。

```sh
python3 -B -m editorial.routes --db editorial.sqlite --port 8101
python3 -B -m board.routes --db board.sqlite --port 8102 --editorial http://127.0.0.1:8101
```

两端仅监听 `127.0.0.1`。请给两端不同的数据库路径。初始化只建库表和索引，重开保留用户资料及现场记录。`samples/workshop.json` 提供展位尺寸及三份格文。样例由接口显式提交，服务启动时不会导入或覆盖资料。

```sh
python3 -B check_project.py
python3 -B -m unittest -v tests.test_proofs.TestProof.test_fit tests.test_show.TestShow.test_close_and_read
```

第一条是平台物化工程提供的标准回归入口，覆盖 `tests` 包。第二条演示校样和完整交班，使用临时 SQLite 库及环回 HTTP。测试会停启两端服务实例并重新打开原库。`POINTWISE_SCENARIO` 行在实际断言后输出可对照的业务值。

## 版务 HTTP

请求和应答使用 JSON。下表的路径参数 `e` 是展位号，`r`、`p`、`i` 分别是草稿修订、校样号和固定稿号。账号式认证和外网接入不在此本机服务范围内。路径内的标识符按 URL 路径段编码。

| 方法与路径 | JSON 请求字段 | 成功结果 |
| --- | --- | --- |
| `POST /exhibits` | `exhibit_id`、`device_id`、`rows`、`columns`、`cell_width` | 201，新展位及 `layout`。完全相同的重报为 200 |
| `GET /exhibits/{e}` | 无 | 200，展位及 `layout`，内含 `revision`、行列和格宽 |
| `POST /exhibits/{e}/drafts` | `expected_revision`、`cells` | 201，新 `revision` 和原样格文。首稿预期修订为 JSON `null` |
| `GET /exhibits/{e}/drafts/{r}` | 无 | 200，指定修订及原格文 |
| `POST /exhibits/{e}/proofs` | `draft_revision` | 201，`proof_id`、稿件及版式修订、格文 `cells` 和占宽 `widths` |
| `POST /exhibits/{e}/issues` | `proof_id` | 201，固定稿 `issue_id`、来源 `proof_id`、`draft_revision`、设备、版式及格文 |
| `GET /issues/{i}` | 无 | 200，签发时保存的固定稿 |

`cells` 是按行排列的字符串数组，例如 `[["A甲"],["乙"]]`。格窗数量、每行格数与格宽为正整数。固定宽度表中，ASCII 大小写字母、数字和普通空格占 1，甲乙丙丁戊己竹编陶印占 2。空串占 0，满宽通过。先检查每行的格数，再从左至右累加整数占宽。校样错误返 422，`row` 和 `column` 从 1 起，未知字符含 `character_index`，超宽含 `width` 和 `limit`。草稿保存允许超宽、未知字符和格数错误，以便随后按校样结果改稿。设备归属冲突、过期预期修订及签发过期校样返 409。未知展位、草稿修订、校样或固定稿返 404。

宽度 3 的展位可以照样录入 `A甲`。校样得到 3，签稿保存原格文。`甲乙` 占 4，需改稿再校样。签发后改草稿时，按原稿号仍领到已签原文。

## 牌机 HTTP

路径参数 `e` 是展位号，`m` 是备牌首执号，`s` 是场号。两个物理面分别为 `P`、`Q`。

| 方法与路径 | JSON 请求字段 | 成功结果 |
| --- | --- | --- |
| `POST /exhibits/{e}/mount` | `panel`、`issue_id` | 201，`state: ready` 及备牌 `receipt` |
| `GET /mounts/{m}` | 无 | 200，原成功备牌首执 |
| `POST /exhibits/{e}/open` | `panel`、`show_id` | 201，开馆首执，含实选面、稿号及 `mount_id` |
| `GET /openings/{s}` | 无 | 200，原开馆首执 |
| `GET /exhibits/{e}/visible` | 无 | 200，当前 `show_id`、实选面、稿号、`mount_id` 和实际格文 |
| `POST /exhibits/{e}/close` | `show_id` | 200，闭馆时的实显快照 |
| `GET /records/{s}` | 无 | 200，原闭馆快照 |

闭馆备牌先核对展位、设备及完整版式，再从首格开始写整面。写败或读回不符返 503，该面失去备妥资格，已实写的格保留。下一次闭馆整面备牌成功可恢复资格。版式或展位错配返 422。营业中的维护返 409，两面均受保护。未备妥、实读不符、已有开馆场或场号已用时开馆返 409。闭馆时读牌及使用不匹配场号关馆返 409。未知展位或历史首执返 404。错误应答含 `error` 字段。按号查询不改变实格或选面。
