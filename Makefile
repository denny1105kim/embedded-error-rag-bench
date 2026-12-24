PYTHON ?= python3
CORPUS ?= data/corpus/records.jsonl
INDEX  ?= index

.PHONY: check tables figures summary test index demo retrieval-check clean

check:            ## verify the score ledger: 11,700 rows, one per cell, scores in 0..2
	$(PYTHON) -m analysis.check_ledger

tables:           ## recompute every table from the raw ledgers
	$(PYTHON) -m analysis.make_tables

summary:          ## SR and SA of every graded cell
	$(PYTHON) -m analysis.summarize

figures:          ## redraw docs/figures/*.png
	$(PYTHON) -m analysis.make_figures

test:             ## ledgers reproduce the thesis numbers; retrieval smoke test
	$(PYTHON) -m pytest -q tests

index:            ## build FAISS, BM25 and the metadata graph from CORPUS (skipped when INDEX is up to date for it)
	@if [ "$$(cat $(INDEX)/.corpus 2>/dev/null)" = "$(CORPUS)" ] && [ $(INDEX)/meta.json -nt $(CORPUS) ]; then \
		echo "$(INDEX) is up to date for $(CORPUS)"; \
	else \
		$(PYTHON) -m retrieval.build_index --corpus $(CORPUS) --out $(INDEX) && echo "$(CORPUS)" > $(INDEX)/.corpus; \
	fi

demo: index       ## retrieval only, no model needed
	$(PYTHON) -m retrieval.ask "undefined reference to \`pthread_create'" --index $(INDEX) --no-llm

retrieval-check: index   ## the index gives the retrieval results of the published runs (400 of 400)
	$(PYTHON) tests/check_published_retrieval.py $(INDEX)

clean:            ## remove the index and caches; runs/ is kept
	rm -rf $(INDEX) .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
