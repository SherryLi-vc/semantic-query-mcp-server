# Structured search

For a request that timed out or was reset, excluding confirmed recoveries, pass this query with the current dataset_id. A record with no recovery information remains UNKNOWN unless the required expression is definitely false.

```json
{"required_constraints":[{"id":"t","definition":"The request timed out."},{"id":"r","definition":"The connection was reset."}],"logical_expression":{"or":["t","r"]},"exclusion_constraints":[{"id":"e","definition":"The incident has recovered."}],"search_mode":"exhaustive"}
```

For the next call set offset to the previous next_offset and reuse the returned query and plan_hash. Never carry dataset IDs between servers or sessions. If a session is lost, import again and verify the snapshot fingerprint before restarting. A complete last page alone does not establish full coverage.

A useful result includes the actual mode, snapshot, ID count in scope, number attempted and successfully judged, separate MATCH/CONFLICT/UNKNOWN/ERROR totals, missing IDs, exact source evidence and the plan used. If terms are provided, compare strict substrings to FTS whole-token results; e.g. a substring can occur inside a larger word.

## Numeric intervals

For a unitless score from 2 through 3 inclusive, call filter_dataset with the original dataset_id and the following argument.

```json
{"number":{"field":"score","op":">=","value":"2"}}
```

Use the returned dataset_id for the upper bound.

```json
{"number":{"field":"score","op":"<=","value":"3"}}
```

Keep both scope_proof steps. Use the final dataset_id for remaining semantic conditions. For a measured value use quantity with an explicit unit. Confirm ambiguous endpoints, units or missing field mappings before searching. Never remove a condition to avoid SQ_SCOPE.

## Measurements in ordinary language

For “under half a second” or “不到半秒”, first verify that duration is a measured metadata field with a value and unit on every record. With that mapping confirmed, pass the current dataset_id and this argument to filter_dataset.

```json
{"quantity":{"field":"duration","op":"<","value":"0.5","unit":"s"}}
```

The server compares compatible units exactly. A duration of 500 ms is outside this strict bound. A request such as “within three seconds” may need clarification about the endpoint. Keep an unresolved comparison visible to the user. If the only source is free text, the field mapping is uncertain, or the condition is part of an OR with a semantic alternative, applying the filter to the whole dataset could discard valid matches.

## Indexed workflow

Use the host-provided field names. Supply field_search with request containing a validated plan and any explicit filters. Use text planning only with an approved host planner. For memory include time_view with mode, at and known_at. Use history for superseded records and as_of for past knowledge. Set timeline to true for a breakdown by time status. Report ACTIVE matches separately from SUPERSEDED or EXPIRED matches. Keep REVIEW_REQUIRED unresolved. A null replacement link can mean the target is outside the result scope. Never reconstruct hidden IDs. Distinguish affirmative evidence, denial and uncertainty. Require a separate causal predicate when causation matters.

Set background to true for a long query. Poll field_page with the returned query_id until DONE or FAILED. On DONE, continue with each opaque cursor until null, or request export true without a cursor. During polling, use progress.phase and its local completed and total counts when present. SCORING counts record and field pairs. REVIEW includes pending records, so use the final judged count for completeness. Older completed jobs may expire under row or evidence limits. Restart expired searches and discard their cursors. Count only MATCH as supported hits. Report scope, scored, judged, counts, lag, complete and recall_risk. Keep temporal status and review reasons with the original field, ID, revision, quote and Unicode code point offsets. An incomplete fast search cannot establish absence.

Use candidate_coverage and evaluation_coverage separately. For a full audit request one export, retain the query and coverage digests, then check the ID partitions in coverage. Do not add skipped_ids to pending_ids because they may overlap. Keep labels and scoring in the evaluator environment. A complete scan alone cannot establish recall against independent labels.



Use the optional boolean trace_routes in a field_search request to inspect phrase offsets, supporting attribute spans, or the highest scoring embedding chunk. route_evidence explains retrieval only. Use evidence and labels for semantic decisions. A ranked candidate can still be PENDING or UNKNOWN.

For profiles with event_keys, preserve event_binding and each quote's event_id through export. Use field_client to verify the configured mapping and request. Keep MISSING_EVENT and AMBIGUOUS_EVENT visible for review. Never join separate visits by similarity or infer causality from co-occurrence. A field spanning multiple events requires upstream segmentation.

For a six-route benchmark use scripts.field_benchmark on a dedicated offline projection. Run collect before amendments. Archive the capture digest separately, verify a complete-mode export with freeze, then pass the sealed bundle and independently pinned gold to score. Report retrieval-only results separately from reviewed predictions. Preserve all positives in recall, including missing candidates, pending and unknown outcomes. Never claim independence from a matching digest.

For administrator diagnostics use backfill or sync with --sync-report. Treat totals as work across all attempts, including stale passes. If exhausted, withhold promotion and retry from the last watermark after source review. A withdrawn count can include previously withdrawn rows. Never infer deletion from missing rows.

The dedicated semantic-query-fields stdio host exposes only field_search and field_page. Use a structured plan in the configured scope. It cannot plan free text, perform online review or maintain an index. If the host rejects an expired session, stop using its cursors. Start a fresh authorized query only after the host has a current verified index. Never switch to raw file ingestion to bypass a rejected request.

多栏审计优先保存原结构化计划和受信数据集名，连同完整导出交给 `python -B -m scripts.field_audit freeze-bound`（标准输入包含 plan、dataset、export）。拒绝时停止评分，检查版本、证据与原计划。缺少独立计划时只报告普通冻结能核实的内容。审计通过仍需独立语义评估。

For new six-route captures require v2. Keep structured predicate values, IDs and pins private. Freeze the complete export against the original capture pin before opening labels. A v1 score is historical only. Recapture from a clean pre-review projection if a v2 check is required.

For structured ranges use the administrator's column_types and allowed operators. Pass exact decimal fractions and long integers as plain decimal strings, dates as YYYY-MM-DD. Preserve source spelling. An untyped CSV string range is lexical. Do not infer numeric semantics or retry a rejected filter without that condition.

When scope verification fails, discard partial pages and sibling handles from that scope. Request a fresh query under current authorization. Never join pages from separate query IDs, including after the source appears to have reverted.

For long fields, inspect extract_over_budget and terms_at_boundary_risk in the administrator's preflight. A nonzero extract_context expands only extraction. A cross-chunk quote is located by its original field offsets. Treat pending terms, including suspected and denied statements, as review material. Do not count them as confirmed matches.

For a cutoff audit on a clean authorized index, use `python -B -m scripts.field_benchmark sweep --profile PROFILE --limits 10 50 100` with the ordinary conjunction request on stdin. Protect the output as source data. Freeze each capture before scoring. Inspect added counts and split ties. For exhaustive requests use complete mode, verify all pages, and report undecided records separately even when a larger fast window adds no candidates.

For progressive exploration with a fixed structured plan use `python -B -m scripts.field_client --profile PROFILE --expand 10 50 --finish-complete` with the request on stdin. Omit mode, limit and expand_from in that input. The last export stands alone. Never concatenate successive windows. Report unselected and selected-but-unfinished counts separately. If the query must cover every record from the outset, use direct complete mode. A failed or expired continuation requires a fresh authorized query.

需要核查跨块向量召回时，请打开 trace_routes 并保留原计划。若返回 embed_contexts，按谓词查看 embedding_windows 的原文输入范围。route_evidence 中的向量片段只定位获胜核心块。两者均不能作为已证实的判断。窗口配置变更须经离线预演、影子重建和校验。

同步失败或状态为 STALE 时，明确撤回可能已经生效。不要继续拼接旧页或通过旧版源文件恢复访问。授权与版本重新核对后再发起新查询。缺行须经完整源对账确认，不能推断已删除。

索引验收时，vector_recall 只证明预先指定的样例进入各自栏位的排名窗口。没有该字段就不能报告已执行样例召回验收。不得从该回执推断语义准确率、生产召回率或发布许可。切换失败后保留原版本，由管理员核对固定样例和授权范围。

若绑定样例的只读索引报告回执不可用，停止拼页。由管理员在相同运行源码下重新核验配置、样例、快照与作业。不得通过关闭强制校验、替换主体或回放旧回执来恢复访问。

大范围查询可给 scripts.field_client 增加 --paged-export --page-size 100。保留最后的回执校验，核对覆盖、未复核和 UNKNOWN 后再报告。直连 MCP 时在最后一页后用相同 query_id 调用 field_page(proof_only=true)，由固定客户端验证。回执不含原文，无法代替结果页。快照失效或摘要不符时丢弃本次分页。

管理员核查历史回填时，可在已有的 sq status 命令附加 --coverage。用 coverage.total.expected 核对授权快照的全部预期工作量，另看 remaining 和 surplus。source_changed 时停止使用旧进度。该检查可能遍历全库，按需执行。ledger_complete 不能替代 verify、索引切换审批或语义验收。

retry-failed 返回 PARTIAL 时，即使 failed 为空也应查看 status --coverage 中的剩余量与额外尾块。需由管理员确认源和版本，完整恢复并重新核验。查询出现 lag 时报告数据或索引待核查。错误和待处理记录均不能归为语义冲突。

Use the configured client with the original request and profile when validating a temporal export. A filtered timeline may omit the successor. Preserve the reported supersession and state this limitation. Do not infer the successor or treat the old match as a current preference. Use the pinned cutoff replay for evaluations.

For local completeness checks, retain the original structured request separately and use field_audit freeze-snapshot with the matching authorized source and index. If only the export is available, report internal consistency only. Distinguish per-predicate vector counts, the intersection scored across all vector predicates, and judged records. A failed snapshot check requires a fresh query or investigation.

Offline claim inspection belongs to the local administrator. Refer reviewers to inspect --claims for a verified single-field page with context. Do not submit suggestions as human corrections, send excerpts outside the approved environment, or use a stale page to amend a record.

After a human page amendment, use the returned continuation.request for the next inspection. REVISIT keeps unfinished records on the current page. END only describes the last page. For a scoped workload count use inspect --claims with summary enabled, never infer global review completion from a single page.

For unmapped or partially quoted records, the administrator can request passages from the same verified page locally. Gaps measure characters outside quotes. They cannot establish whether an attribute is missing or correct. Refresh after any review or source change.

For fast searches, inspect candidate_gaps when present. ranked_omitted records scored above zero but fell outside the window. unrouted records received no route and cannot be recovered by raising that window alone. complete_only includes records beyond the fast limit. Use --adaptive with --expand to avoid redundant fast windows or include a tied group within the ceiling. Keep --finish-complete for exhaustive requests. Check lag, outstanding, UNKNOWN and the final complete flag separately.

For large failed jobs, administrators can inspect status --failures locally with a JSON object on stdin. Keep field, kind and size fixed across cursors. Exit 1 can carry a valid page from an incomplete job. Discard old cursors after repair. Use --coverage separately to check missing work.

For one outcome of a DONE query, use field_page with the same query_id and group MATCH, CONFLICT, UNKNOWN, ERROR, PENDING or STALE. Start each group without a cursor and keep group fixed until its cursor is null. view.count measures that group only. Report original scope, complete, counts and recall risk. Group proof_only receipts use field-view-v1. Use the ungrouped export for a full coverage audit.

If a resume overlaps cancellation and returns CANCELLED, keep the task stopped. A later intentional resume can continue on the same authorized snapshot. For STALE, inspect the current source and synchronize against the recorded watermark. Confirm completion and verification before switching indexes.

For a free-text field query on a planner-enabled host, keep the original request in protected storage. Check the returned planning.plan against the intended fields and logical operators. Use field_audit freeze-snapshot with the unmodified request and full export to verify the field-intent-v1 receipt offline. A matching digest cannot establish semantic equivalence. If the plan changes the meaning, clarify the query before using the results. Treat the plan itself as sensitive.

On an approved planner-enabled MCP host, start progressive text search with the original plan string, mode fast, a limit, and explicit expand_from null. Inspect planning.plan before continuing. Send the unchanged original text and settings with expand_from set to the preceding query_id. Raise the limit or switch to complete and omit the limit. The host reuses the validated tree. Stop on any plan drift, expired permission or snapshot change. Preserve each exact request including its parent for local audit. Only the last export represents the current results. The standalone offline CLI still requires structured plans.

### Offline single-dataset scan verification

From the project root, the operator can use
`python -I -B scripts/scan_admin.py audit` with the scripts.audit_pages
arguments including mandatory --pages-sha256. For scripts.complete_scan use
`python -I -B scripts/scan_admin.py complete` with --hybrid-sha256 and,
when --remainder is present, --remainder-sha256. Obtain each archive digest and
tail independently. Use the same immutable runtime and approved snapshot.
The first complete invocation only prepares the child request. Verify both
archives before reporting combined coverage. This operator tool cannot run
model calls or grant access. Do not send records or archives through chat.

For an approved offline field runtime use the operator's isolated
`python -I -B scripts/field_archive.py query` with the original
structured request on stdin. It uses the host profile and paged verification.
Use --expand START CEILING --finish-complete only for progressive retrieval.
Keep request_sha256 and archive_sha256 independently. The audit action takes
--request-sha256 and --archive-sha256 plus a JSON object containing the
original request and archive on stdin. Use only the final archive.export for
results. Check completeness, skipped and unfinished records, and UNKNOWN
separately. Never place private archives in chat.
