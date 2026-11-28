# Star Schema dbt Docs

The models run in four layers: **staging** cleans each source table, **intermediate** resolves drug identity and builds case-level drug-reaction pairs, **marts** is the reusable star schema (one fact table, three dimensions), and **serving** holds the pre-aggregated tables the API and Power BI read. Signal scores (IC/IC025) live in serving, computed from the same drug-reaction pairs as the fact table.

## Mermaid ER
```mermaid
erDiagram
    dim_drug ||--o{ fct_adverse_events : "drug_key"
    dim_reaction ||--o{ fct_adverse_events : "reaction_key"
    dim_demographics ||--o{ fct_adverse_events : "demographics_key"
```

Serving tables (keyed on `identity_key`, not surrogate keys):
```mermaid
erDiagram
    srv_drug ||--o{ srv_signals : "identity_key"
    srv_signals ||--|{ srv_pair_quarters : "identity_key, reaction_pt"
```

## Mermaid DAG
```mermaid
flowchart LR
    subgraph sources["Sources"]
        demo[(faers.demo)]
        drug[(faers.drug)]
        reac[(faers.reac)]
        outc[(faers.outc)]
        rxcui[(rxnav.rxcui)]
        related[(rxnav.related)]
        seed_map[(seed: biologic_split_map)]
    end

    subgraph staging["Staging"]
        stg_demo[stg_demo]
        stg_drug[stg_drug]
        stg_reac[stg_reac]
        stg_outc[stg_outc]
        stg_rxcui[stg_rxnav_rxcui]
        stg_related[stg_rxnav_related]
    end

    subgraph int_identity_sg["Intermediate: drug_identity"]
        int_lookup[int_drugname_lookup]
        int_resolved[int_drug_resolved]
        int_pieces[int_piece_ingredients]
        int_identity[int_prod_ai_identity]
    end

    subgraph int_events_sg["Intermediate: events"]
        int_demo[int_case_demographics]
        int_pairs[int_drug_reaction_pairs]
        int_cont[int_contingency]
    end

    subgraph marts["Marts (star schema)"]
        dim_drug[dim_drug]
        dim_reaction[dim_reaction]
        dim_demographics[dim_demographics]
        fct[fct_adverse_events]
    end

    subgraph serving["Serving"]
        srv_drug[srv_drug]
        sig[srv_signals]
        pq[srv_pair_quarters]
    end

    demo --> stg_demo
    drug --> stg_drug
    reac --> stg_reac
    outc --> stg_outc
    rxcui --> stg_rxcui
    related --> stg_related

    stg_drug --> int_lookup
    stg_drug --> int_resolved
    int_lookup --> int_resolved
    int_resolved --> int_pieces
    stg_rxcui --> int_pieces
    stg_related --> int_pieces
    seed_map --> int_pieces
    int_resolved --> int_identity
    int_pieces --> int_identity

    stg_demo --> int_demo
    int_resolved --> int_pairs
    int_identity --> int_pairs
    stg_reac --> int_pairs
    int_demo --> int_pairs
    int_pairs --> int_cont

    int_identity --> dim_drug
    int_pairs --> dim_reaction
    int_demo --> dim_demographics
    int_pairs --> fct
    int_demo --> fct
    stg_outc --> fct

    int_pairs --> pq
    int_cont --> sig
    pq --> sig
    dim_drug --> srv_drug
    sig --> srv_drug
```

## Design rationale
1. **Why (case, drug, reaction) fact grain instead of just case?** Case-level grain would force the user to perform the same action this dbt pipeline constructs in order to find relationships between drug and reaction. This triple isolates each drug-reaction pair, the unit every disproportionality score is computed on.
2. **Why outcomes as boolean flags instead of a FK or bridge table?** Outcomes are many to many. For example, the same case may result in hospitalization and death. So, a foreign key could not match directly to a single outcome row. While a bridge table is a valid move, it introduces complexity and an additional table for maintenance and running. Boolean flags in the fact table keep the grain clean and let analysts simply query "where has_death = 1".
3. **Why dim_drug keyed on identity_key instead of drugname?** A drugname is a spelling, not a drug: Vicodin, Norco and "HYDROCODONE/ACETAMINOPHEN" were 390 separate drugnames splitting one drug's cases. identity_key is the sorted set of RxNorm ingredient identities for a prod_ai string (`int_prod_ai_identity`), so brands, generics, salt forms and ingredient order collapse to one drug (139,460 PS drugnames → 11,954 drugs). The label shown is the most-reported prod_ai string for that key. PS rows with no identity (no prod_ai, ambiguous `OR` strings, non-specific placeholders; ~2%) stay in the PRR/ROR background (c, d, N) but get no drug_key. Route is not part of the key or the fact table: it is messy (null, or "orally", "swallowed", "mouth" for the same thing) and nothing in the MVP uses it.
4. **Why int models as tables?** An ephemeral is inlined and recomputed inside every model that uses it. Nearly every intermediate model has more than one consumer (`int_drug_reaction_pairs` feeds the fact, `dim_reaction`, `int_contingency` and `srv_pair_quarters`), and several are expensive joins over ~60M rows, so tables are the default. They also make each step inspectable when debugging identity resolution.
5. **Why filter by PS (primary suspect) in the intermediate model?** This is pharmacovigilance convention. PRR and ROR are only used with primary suspect drugs. Including concomitant drugs would inflate denominators and dilute real signal.
6. **Why source serving tables from intermediates and not the fact?** `int_drug_reaction_pairs` already has the exact grain the signal math needs, plus `is_lw` and `report_quarter`, without the dimension keys and outcome flags. `int_contingency` computes a/b/c/d once and `srv_signals` reads it. The star schema and the serving tables are siblings built on the same pairs: the star is for open-ended slicing, serving is pre-aggregated for known queries.
7. **Why rank by IC025, and why are stimulated-reporting columns caveats rather than filters?** PRR and ROR explode on small counts: a pair with a = 3 and a tiny expected count outranks a pair with a = 962. IC (BCPNN) adds +0.5 shrinkage, so small-count pairs are pulled toward 0, and IC025 (the lower credibility bound) ranks by the evidence rather than the ratio. That is why `srv_signals` is unfiltered and the PRR/ROR marts were retired (`dbt/_archive/`; Power BI recomputes both from a/b/c/d for comparison). Litigation and media floods (ranitidine 2021) are real reports that inflate counts, so they are flagged, not dropped: `pct_lw` (lawyer-reported share), `peak_quarter_share` (burstiness), and `ic_nolw`/`ic025_nolw`, which recompute the whole 2x2 table without LW cases. `int_contingency` carries both count sets so the counting lives in one model. `int_drug_reaction_pairs` carries `is_lw` and `report_quarter` per case for this. `srv_pair_quarters` (cases per pair per quarter, LW and non-LW) feeds the pair-detail time chart, and `srv_signals` takes its peak quarter from it; ties go to the earliest quarter so the peak is stable across rebuilds.
8. **Why a separate serving layer?** Marts hold reusable business entities; serving holds tables shaped for one consumer (the API and Power BI). Keeping them apart keeps every arrow pointing forward: `dim_drug` stays a pure dimension, and `srv_drug` adds `n_signals` from `srv_signals`. Before the split, `dim_drug` read from the signals mart, so a dimension depended on its own downstream output. The `srv_` prefix makes it obvious in SQL and in the API which tables are a contract with an outside consumer.
