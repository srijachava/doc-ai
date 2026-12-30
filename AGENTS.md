# Scope
This directory is exclusively the AI-Powered Document Intelligence System from the user's résumé. Do not read, modify, run, stop, or reuse services from Vital Observatory or other projects.
Implement FastAPI, ChromaDB, BM25, LangChain, Docker, Nomic embeddings, four formats, three chunking strategies, synchronized indexes, top-10 retrieval per index, RRF, top-20 reranking to five passages, grounded citations, verification, and three confidence dimensions. Validate the 5,000-chunk claim before reporting it as achieved. The user has explicitly requested a premium web dashboard for managing this system. Keep it inside this application on port 8100. Portfolio deliverables remain outside scope.

The user also requested top-positioned metrics, an embedded document viewer, relevant-source highlights, and basic-question checks. Read-only viewer resources are authorized. Preserve original documents; render uploaded HTML as text, keep viewer libraries local, and distinguish highlights from proof of answer correctness. Do not claim browser verification succeeded if the saved origin policy blocks it.

The user explicitly authorized a question benchmark, exact evidence quotes with page links, and faster streamed answers with visible verification. Keep benchmark fixtures in a separate corpus. Drafts must stay unverified until a terminal checked result; never expose private thinking or raw structured JSON as answer text. Preserve JSON API compatibility.

Graph/figure questions may use extracted numbered captions and nearby prose. The current model is text-only: always distinguish this from image interpretation, preserve figure/page scope, and report missing or omitted figures explicitly. Never claim a vision model was used without sending the images to one.

The user authorized UF NaviGator AI Toolkit integration with a server-only key and a model dropdown. Keep secrets out of source/browser/API metadata and use the verified UF HTTPS endpoint. Preserve local Nomic embeddings and existing indexes. Bind generation/verification per request, include provider/model in cache identity, and never silently fall back to another provider on an error.
