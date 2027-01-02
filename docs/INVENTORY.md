# WORKSPACE INVENTORY: projects
Scope: mail | Listed Files: 159 (5.65M) | Collapsed Cache Dirs: 2 (226 files)

## mail (5 files, 28.3K)
- .gitignore | 1.3K 71L
- LICENSE | 10.5K 190L
- Makefile | 15.8K 343L
- project.json | 293B 14L | json:dict(schema_version,name,version,+6)
- README.md | 529B 21L

## mail/bin (4 files, 14.1K)
- dispatch_rfqs.py | 2.0K 59L | cli; fn:buildCliParser,parseCliArgs,main
- mail_hub.py | 828B 27L | cli; fn:main
- mmail | 928B bin
- run_rfq_auto.py | 10.4K 319L | cli; fn:buildParser,parseArgs,run,+1

## mail/data (4 files, 3.56M)
- .gitignore | 277B 22L
- draft_output.json | 6.6K 53L | json:dict(replies_to_stage,quotes_extracted)
- PENDING_DRAFT_PROMPT.md | 48.0K 815L
- rfq_uid_cache.json | 3.50M large
- [cache/archive] _uid_attachments/ | 212 files, 68.02M (collapsed)

## mail/data/prompts (0 files, 0B)
- [cache/archive] archive/ | 14 files, 469.3K (collapsed)

## mail/docs (8 files, 197.6K)
- AGENTS.md | 7.9K 114L
- CHANGELOG.md | 13.9K 247L
- CLI.md | 10.4K 142L
- DECISIONS.md | 15.2K 236L
- DESIGN.md | 16.0K 248L
- IMPLEMENTATION.md | 2.3K 39L
- INTERFACE.md | 130.5K 994L
- ROADMAP.md | 1.5K 26L

## mail/lib/python/mxy/mail (1 files, 1.5K)
- __init__.py | 1.5K 49L

## mail/lib/python/mxy/mail/catalog (8 files, 132.8K)
- __init__.py | 596B 21L
- ContactDir.py | 19.8K 535L | ✓test; cls:ContactDir(8m:handlesPath,normalizeChannel,normalizeHandle,loadOverlay,buildDir,upsertHandles,resolveByHandle,resolveTarget)
- ContactUpserter.py | 22.4K 598L | ✓test; cls:ContactUpserter(8m:saveJsonAtomic,appendNote,upsertContact,applyUpserts,loadLedger,mergeFacts,saveLedger,writeSummary)
- MimeBuilder.py | 11.2K 305L | ✓test; cls:MimeBuilder(14m:parseEmails,parseDomains,vendorEmails,badEmails,extraCc,cleanSubjLabel,mergeCc,bomMeta,+6)
- PackageCatalog.py | 22.4K 535L | ✓test; cls:PackageCatalog(13m:defaultDeadline,shortItemLabel,normalizeBomItems,extractBodyTmpl,personKey,parseRoles,filterByCategory,filterByRegex,+5)
- PartyInspector.py | 22.5K 606L | ✓test; cls:PartyInspector(7m:formatDirectory,resolveSingle,latestTargetId,ackParty,resolveTranscriptPath,readTranscript,formatDetail)
- ProfileCatalog.py | 16.3K 443L | ✓test; cls:ProfileCatalog(8m:profilesPath,builtinProfiles,loadProfiles,getProfile,saveProfile,resolveHooks,validateOutbound,renderDraft)
- ShardLoader.py | 17.6K 449L | ✓test; cls:ShardLoader(8m:normalizeSlug,personKey,parseRoles,filterByCategory,compileRegex,filterByRegex,parseShard,buildContacts)

## mail/lib/python/mxy/mail/cli (13 files, 231.9K)
- __init__.py | 592B 21L
- AstImportAudit.py | 14.0K 389L | ✓test; cls:AstImportAudit(10m:clearCache,parseFile,hasPackageExports,enclosingContext,scanRetiredRefs,checkImportTree,checkClassSpanTree,inspectImports,+2)
- CyclePackager.py | 27.7K 639L | ✓test; cls:CyclePackager(12m:outputPath,inspectPrompt,resolveContext,resolveTierSpec,renderAlignmentBlock,enrichPrompt,buildAttachSpec,buildPayload,+4)
- CycleRunner.py | 26.0K 658L | ✓test; cls:CycleRunner(10m:statePath,loadState,saveState,snapshotFile,loadRecords,enqueueCycle,awaitIngest,refreshCockpit,+2)
- Dispatcher.py | 26.1K 704L | ✓test; cls:Dispatcher(10m:printPaths,runAdd,runLog,runShow,runAck,runStatus,runCalls,runMigrate,+2)
- DmarcRuaAnalyzer.py | 28.0K 626L | ✓test; cls:DmarcRuaAnalyzer(10m:parseXmlBytes,parseEmlBytes,loadPath,loadImap,summarize,renderReport,resolveTarget,syncCliFlags,+2)
- HubRunner.py | 17.9K 490L | ✓test; cls:HubRunner(4m:buildParser,parseArgs,buildHubAdapter,run)
- OfflineHandlers.py | 10.8K 296L | ✓test; cls:OfflineHandlers(6m:printPaths,runAdd,runLog,runShow,runAck,runMigrate)
- PackageAudit.py | 17.5K 444L | ✓test; cls:PackageAudit(10m:collectTargets,auditSubpackages,auditFlatShims,auditPart1Refs,auditPart2Refs,inspectImports,inspectClassSpans,auditSourceText,+2)
- Parser.py | 28.7K 636L | ✓test; cls:Parser(7m:buildParser,extractRoot,extractDataDir,loadVendorEpilog,extractPosTokens,failMissingProj,parseArgs)
- Router.py | 17.9K 453L | ✓test; cls:Router(6m:categoryTokens,resolveCategory,resolveSubcommand,formatHelp,translateArgs,run)
- ShellRepl.py | 5.7K 150L | ✓test; cls:ShellRepl(3m:promptText,runLine,run)
- WatchCommand.py | 10.9K 297L | ✓test; cls:WatchCommand(4m:syncCliFlags,registerCli,formatRules,dispatchCli)

## mail/lib/python/mxy/mail/core (10 files, 191.8K)
- __init__.py | 593B 21L
- IdentityPolicy.py | 9.1K 257L | ✓test; cls:IdentityPolicy(10m:extractAddresses,fromConfig,allDomains,allAddresses,isFirstPartyDomain,isFirstPartyAddress,isFirstPartySender,filterExternalAddrs,+2)
- OpsecPolicy.py | 11.4K 310L | ✓test; cls:OpsecPolicy(7m:categoryPreset,resolvePolicy,findViolations,validateOutbound,checkOutbound,extractManifestSpecs,summarizeManifest)
- Paths.py | 23.5K 622L | ✓test; cls:Paths(46m:discoverProjects,promptsDir,repoPromptsDir,activeStateDir,ensureDirs,missingFiles,configPath,watchlistPath,+38)
- ProjectConfig.py | 23.0K 622L | ✓test; cls:ProjectConfig(17m:normalizeCategory,validateCategory,defaultForProject,fromDict,loadStrict,load,categoryPreset,resolvePolicy,+9)
- PromptCatalog.py | 12.2K 319L | ✓test; cls:PromptCatalog(8m:readSnippet,expandSnippets,readPrompt,extractSection,hydrateVars,renderJsonSchema,renderManifestSec,renderDraftHeader)
- PromptRenderer.py | 28.0K 681L | ✓test; cls:PromptRenderer(6m:writeQuotesVsBom,writeDashboard,writeBounceReport,printAlertBox,printStatusTable,buildDraftPrompt)
- StateStore.py | 24.9K 638L | ✓test; cls:StateStore(16m:isOutreach,stripHeavyFields,initThreadState,offlineStatus,isThreadActive,loadUidCache,saveUidCache,loadState,+8)
- VarianceResolver.py | 34.1K 632L | ✓test; cls:VarianceResolver(13m:isEnabled,listModes,listSkuIds,classifyDomain,validateOpsec,resolveBopDeltas,resolveBaseline,buildRollup,+5)
- Watchlist.py | 24.9K 625L | ✓test; cls:Watchlist(9m:isFreemailDomain,validateRule,loadFile,loadMerged,addRule,removeRule,matchesEntry,buildRawTerms,+1)

## mail/lib/python/mxy/mail/dispatch (9 files, 141.5K)
- __init__.py | 597B 21L
- CallMutator.py | 12.6K 339L | ✓test; cls:CallMutator(4m:saveJsonPretty,opsecBanner,updateEmails,ingestAudio)
- CallWorkflow.py | 22.0K 581L | ✓test; cls:CallWorkflow(9m:gmailThreadUrl,opsecBanner,callScript,buildQueue,formatQueue,printQueue,updateEmails,ingestAudio,+1)
- DraftClient.py | 2.6K 76L | ✓test; cls:DraftClient(4m:serializeMessage,stageEml,appendImap,stageDraft)
- DraftRunner.py | 23.9K 651L | ✓test; cls:DraftRunner(14m:collectBurst,isMultiVendorTo,buildReplyAll,resolveSubjectRefs,validateFullDraft,validateDraft,runPreview,runDraft,+6)
- EmailDraftExporter.py | 15.3K 406L | ✓test; cls:EmailDraftExporter(6m:normalizeSlug,buildPayload,formatBlock,formatBlocks,exportReplies,exportNudges)
- OutboundSender.py | 23.0K 632L | ✓test; cls:OutboundSender(5m:augmentQuery,runPreview,stageUpsertedInitials,runStage,runSend)
- OutreachStager.py | 19.8K 529L | ✓test; cls:OutreachStager(5m:sanitizeText,resolvePolicy,validateOpsec,gmailUrl,upsertAndStage)
- ReplyHeaders.py | 21.6K 550L | ✓test; cls:ReplyHeaders(10m:collectBurst,isMultiVendorTo,normalizeReplyTargets,buildReplyAll,ensureRePrefix,normalizeReplySpec,resolveSubjectRefs,buildReplyMime,+2)

## mail/lib/python/mxy/mail/hub (7 files, 79.8K)
- __init__.py | 592B 21L
- Adapter.py | 5.3K 140L | ✓test; cls:Adapter(10m:normalizeEmail,extractDomain,isConsumerAccount,isWorkspaceAccount,selectAdapterKind,adapterKind,supportsAccount,assertSupported,+2)
- ChatAdapter.py | 10.6K 298L | ✓test; cls:ChatAdapter(8m:resolveAccountEmail,threadsPath,supportsAccount,loadBindings,resolveThreadKey,buildTargetUrl,buildCardPayload,publishEnvelope)
- MessageEnvelope.py | 11.8K 320L | ✓test; cls:MessageEnvelope(10m:utcNowIso,buildThreadKey,buildQuarantineKey,dedupKey,fromWebhook,createOutbound,toDict,toJsonlLine,+2)
- Server.py | 20.7K 565L | ✓test; cls:Server(6m:defaultActions,defaultPolicy,verifySignature,dispatchRequest,resolvePort,createHttpServer)
- ThreadRouter.py | 21.7K 592L | ✓test; cls:ThreadRouter(12m:ledgerPath,stagingPath,loadEnvelopes,envelopesForContact,refreshTranscript,ingestInbound,loadStaged,listThreads,+4)
- WebAdapter.py | 9.1K 239L | ✓test; cls:WebAdapter(7m:feedPath,supportsAccount,loadFeed,formatCard,buildTelegramReq,buildDiscordReq,publishEnvelope)

## mail/lib/python/mxy/mail/message (12 files, 177.7K)
- __init__.py | 596B 21L
- DmarcGraduationEvaluator.py | 17.6K 452L | ✓test; cls:DmarcGraduationEvaluator(5m:computeSpan,recommendedDns,checkSubdomainIsolation,evaluate,renderReport)
- DocExtractor.py | 14.3K 371L | ✓test; cls:DocExtractor(5m:extractDocx,extractPptx,ocrPdf,extractText,upgradePdfs)
- EpisodePartitioner.py | 21.0K 601L | ✓test; cls:EpisodePartitioner(10m:normalizeSubject,extractHandles,parseRefs,estimateBytes,classifyBulk,filterInbox,rotateShards,mergeMode1,+2)
- HtmlRenderer.py | 7.1K 191L | ✓test; cls:HtmlRenderer(9m:escapeMdCell,renumberItems,boldLeadIn,sanitizeProse,formatInlineMd,classifyListLine,markdownToHtml,stripMd,+1)
- ImapIndexer.py | 19.7K 544L | ✓test; cls:ImapIndexer(14m:safeLogout,quoteRaw,selectMailbox,ensureLabel,applyLabel,fetchHeaders,indexHeaders,matchVendor,+6)
- MailParser.py | 12.2K 328L | ✓test; cls:MailParser(10m:hasInlineCue,stripQuoted,refreshInline,extractRefPrefixes,detectBounceDsn,isVacationOoo,parseEmailBytes,sharedIdentifiers,+2)
- SidecarWriter.py | 11.4K 300L | ✓test; cls:SidecarWriter(10m:textDigest,sanitizeStem,assertNotSibling,resolveSidecarPath,formatSidecarDoc,writeAtomicSha256,buildPreview,writeSidecar,+2)
- SyncProgress.py | 8.0K 219L | ✓test; cls:SyncProgress(4m:startDownloadTable,startThreadTable,recordThread,emitReceipts)
- ThreadSyncer.py | 28.0K 652L | ✓test; cls:ThreadSyncer(1m:syncThreads)
- TranscriptCompiler.py | 27.5K 639L | ✓test; cls:TranscriptCompiler(10m:personSlug,isBareAck,isSubstantive,formatYaml,buildParticipants,compileNodes,renderShard,compileRecord,+2)
- VendorMatcher.py | 10.4K 307L | ✓test; cls:VendorMatcher(4m:extractRefPrefixes,sharedIdentifiers,scoreSharedText,belongsToVendor)

## mail/lib/python/mxy/mail/status (11 files, 225.2K)
- __init__.py | 595B 21L
- CardRenderer.py | 22.9K 622L | ✓test; cls:CardRenderer(10m:openTag,el,stylesheet,gmailThreadUrl,renderBadge,renderKpiStrip,renderBomTable,renderVendorRows,+2)
- CockpitExporter.py | 25.9K 622L | ✓test; cls:CockpitExporter(7m:outputPath,validateRole,classifyBucket,redactEmails,buildPayload,projectForRole,exportCockpit)
- DossierStitcher.py | 22.4K 636L | ✓test; cls:DossierStitcher(12m:sanitizeText,isLegacyLayerA,promoteLegacy,parseFrontmatter,nodeRank,inspectFreshness,parseRecordsJsonl,readRecords,+4)
- HtmlRenderer.py | 8.7K 262L | ✓test; cls:HtmlRenderer(2m:renderHtml,writeReport)
- ModelBuilder.py | 23.2K 517L | ✓test; cls:ModelBuilder(3m:buildBomCategory,buildOutreachCat,buildModel)
- NextStepsCompiler.py | 37.2K 676L | ✓test; cls:NextStepsCompiler(10m:mdPath,jsonPath,parseTranscript,analyzeThread,compileRollup,renderMarkdown,writeRollup,syncCliFlags,+2)
- QuoteClassifier.py | 15.7K 485L | ✓test; cls:QuoteClassifier(11m:formatMoney,formatVariance,isCapexItem,parseDateTs,computeTiming,numericQuote,allPackageItems,scopedItemNums,+3)
- Reporter.py | 18.4K 501L | ✓test; cls:Reporter(11m:formatMoney,formatVariance,parseDateTs,computeTiming,numericQuote,itemQuotesMap,inferScope,classifyUrgency,+3)
- SummaryStore.py | 26.1K 632L | ✓test; cls:SummaryStore(14m:saveJsonAtomic,load,resolveEntry,readAnalysisFacts,save,normalizeInput,validateEntry,realMessages,+6)
- WaveExporter.py | 24.2K 583L | ✓test; cls:WaveExporter(10m:outputPath,wavesDir,selectCandidates,packWaves,writeWavePacks,buildSprintSpec,exportCorpus,syncCliFlags,+2)

## mail/tests/python/mxy/mail/catalog (7 files, 63.0K)
- TestContactDir.py | 8.7K 227L | cli; cls:TestContactDir(6m)
- TestContactUpserter.py | 10.1K 256L | cli; cls:TestContactUpserter(7m)
- TestMimeBuilder.py | 7.3K 187L | cli; cls:TestMimeBuilder(7m)
- TestPackageCatalog.py | 6.1K 157L | cli; cls:TestPackageCatalog(4m)
- TestPartyInspector.py | 17.1K 449L | cli; cls:TestPartyInspector(7m)
- TestProfileCatalog.py | 9.2K 232L | cli; cls:TestProfileCatalog(5m)
- TestShardLoader.py | 4.5K 125L | cli; cls:TestShardLoader(4m)

## mail/tests/python/mxy/mail/cli (12 files, 175.5K)
- TestAstImportAudit.py | 5.1K 130L | cli; cls:TestAstImportAudit(6m)
- TestCyclePackager.py | 16.3K 395L | cli; cls:TestCyclePackager(8m)
- TestCycleRunner.py | 18.3K 497L | cli; cls:TestCycleRunner(9m)
- TestDispatcher.py | 32.2K 739L | cli; cls:_FakeImap(6m),TestDispatcher(18m)
- TestDmarcRuaAnalyzer.py | 17.7K 446L | cli; cls:_FakeDmarcImap(5m),TestDmarcRuaAnalyzer(8m)
- TestHubRunner.py | 12.5K 336L | cli; cls:TestHubRunner(5m)
- TestOfflineHandlers.py | 10.4K 277L | cli; cls:TestOfflineHandlers(7m)
- TestPackageAudit.py | 24.1K 589L | cli; cls:TestPackageAudit(11m)
- TestParser.py | 16.2K 424L | cli; cls:TestParser(13m)
- TestRouter.py | 9.2K 225L | cli; cls:_StubDispatcher(1m),TestRouter(11m)
- TestShellRepl.py | 6.0K 156L | cli; cls:TestShellRepl(11m)
- TestWatchCommand.py | 7.6K 174L | cli; cls:TestWatchCommand(6m)

## mail/tests/python/mxy/mail/core (9 files, 89.5K)
- TestIdentityPolicy.py | 8.3K 210L | cli; cls:TestIdentityPolicy(12m)
- TestOpsecPolicy.py | 6.4K 171L | cli; cls:TestOpsecPolicy(6m)
- TestPaths.py | 9.2K 212L | cli; cls:TestPaths(7m)
- TestProjectConfig.py | 12.9K 338L | cli; cls:TestProjectConfig(10m)
- TestPromptCatalog.py | 5.9K 141L | cli; cls:TestPromptCatalog(4m)
- TestPromptRenderer.py | 13.0K 326L | cli; cls:TestPromptRenderer(5m)
- TestStateStore.py | 10.3K 258L | cli; cls:TestStateStore(6m)
- TestVarianceResolver.py | 13.1K 315L | cli; cls:TestVarianceResolver(6m)
- TestWatchlist.py | 10.3K 224L | cli; cls:TestWatchlist(8m)

## mail/tests/python/mxy/mail/dispatch (8 files, 88.5K)
- TestCallMutator.py | 7.6K 200L | cli; cls:TestCallMutator(5m)
- TestCallWorkflow.py | 8.9K 249L | cli; cls:TestCallWorkflow(4m)
- TestDraftClient.py | 6.5K 165L | cli; cls:_FakeImap(2m),TestDraftClient(7m)
- TestDraftRunner.py | 18.1K 454L | cli; cls:_FakeImap(4m),TestDraftRunner(15m)
- TestEmailDraftExporter.py | 10.5K 260L | cli; cls:TestEmailDraftExporter(6m)
- TestOutboundSender.py | 12.1K 326L | cli; cls:_FakeTtyStdin(1m),_FakeImap(4m),+1
- TestOutreachStager.py | 8.2K 215L | cli; cls:_FakeImap(2m),TestOutreachStager(6m)
- TestReplyHeaders.py | 16.6K 430L | cli; cls:TestReplyHeaders(12m)

## mail/tests/python/mxy/mail/hub (6 files, 57.4K)
- TestAdapter.py | 5.8K 150L | cli; cls:_WorkspaceStub(2m),TestAdapter(9m)
- TestChatAdapter.py | 12.5K 321L | cli; cls:TestChatAdapter(14m)
- TestMessageEnvelope.py | 5.5K 146L | cli; cls:TestMessageEnvelope(7m)
- TestServer.py | 13.5K 385L | cli; cls:_StubAuth(1m),TestServer(8m)
- TestThreadRouter.py | 12.0K 317L | cli; cls:TestThreadRouter(8m)
- TestWebAdapter.py | 8.2K 204L | cli; cls:TestWebAdapter(7m)

## mail/tests/python/mxy/mail/message (11 files, 109.1K)
- TestDmarcGraduationEvaluator.py | 10.3K 261L | cli; cls:TestDmarcGraduationEvaluator(7m)
- TestDocExtractor.py | 9.5K 237L | cli; cls:TestDocExtractor(6m)
- TestEpisodePartitioner.py | 11.7K 316L | cli; cls:TestEpisodePartitioner(6m)
- TestHtmlRenderer.py | 3.3K 88L | cli; cls:TestHtmlRenderer(7m)
- TestImapIndexer.py | 12.3K 306L | cli; cls:_FakeImap(5m),TestImapIndexer(12m)
- TestMailParser.py | 9.0K 227L | cli; cls:TestMailParser(6m)
- TestSidecarWriter.py | 7.0K 173L | cli; cls:TestSidecarWriter(7m)
- TestSyncProgress.py | 7.0K 170L | cli; cls:TestSyncProgress(6m)
- TestThreadSyncer.py | 16.2K 380L | cli; cls:_FakeSyncImap(4m),TestThreadSyncer(4m)
- TestTranscriptCompiler.py | 12.9K 325L | cli; cls:TestTranscriptCompiler(5m)
- TestVendorMatcher.py | 9.9K 263L | cli; cls:TestVendorMatcher(6m)

## mail/tests/python/mxy/mail/status (10 files, 121.5K)
- TestCardRenderer.py | 8.4K 224L | cli; cls:TestCardRenderer(6m)
- TestCockpitExporter.py | 13.8K 359L | cli; cls:TestCockpitExporter(4m)
- TestDossierStitcher.py | 14.1K 357L | cli; cls:TestDossierStitcher(7m)
- TestHtmlRenderer.py | 6.9K 176L | cli; cls:TestHtmlRenderer(3m)
- TestModelBuilder.py | 8.6K 222L | cli; cls:TestModelBuilder(3m)
- TestNextStepsCompiler.py | 24.3K 575L | cli; cls:TestNextStepsCompiler(9m)
- TestQuoteClassifier.py | 7.5K 197L | cli; cls:TestQuoteClassifier(9m)
- TestReporter.py | 7.1K 183L | cli; cls:TestReporter(4m)
- TestSummaryStore.py | 18.7K 504L | cli; cls:TestSummaryStore(10m)
- TestWaveExporter.py | 12.0K 293L | cli; cls:TestWaveExporter(4m)

## mail/web (4 files, 19.1K)
- app.js | 9.1K 272L
- index.html | 2.4K 72L
- status_report.css | 4.4K 90L
- styles.css | 3.2K 211L
