# int_contingency: a 2×2 table for every drug–reaction pair, built in one pass.

**Problem:** Scoring a drug–reaction signal needs four counts (a, b, c, d) for every pair, and counting each pair separately across 20M cases doesn't scale.

## Count the pairs, then derive the rest

Count `a` (cases with both the drug and the reaction) for each pair, then get `b`, `c` and `d` from the drug totals, reaction totals and grand total by subtraction.

```sql
with pair_counts as (

	select
		identity_key,
		reaction_pt,
		count(distinct primaryid) as a,
        count(distinct primaryid) filter (where not is_lw) as a_nolw

	from {{ ref('int_drug_reaction_pairs') }}

  where identity_key is not null

	group by identity_key, reaction_pt

),

-- ... drug_counts, reaction_counts, total_cases: same pattern, one grouping each

contingency_table as (

	select
		p.identity_key,
		p.reaction_pt,
		p.a,
        p.a_nolw,

		-- b is cases with drug but not reaction
		d.drug_total - p.a as b,
        d.drug_total_nolw - p.a_nolw as b_nolw,

		-- c is cases with reaction but not drug
		r.reaction_total - p.a as c,
        r.reaction_total_nolw - p.a_nolw as c_nolw,

		-- d is cases without drug or reaction
		t.n - d.drug_total - r.reaction_total + p.a as d,
        t.n_nolw - d.drug_total_nolw - r.reaction_total_nolw + p.a_nolw as d_nolw

	from pair_counts p
	join drug_counts d on p.identity_key = d.identity_key
	join reaction_counts r on p.reaction_pt = r.reaction_pt
	cross join total_cases t

)
```

## What it feeds

`srv_signals` turns each row into an information component (IC) and its lower credibility bound (IC025), which drives the live site.

```sql
cast((a + b) * (a + c) / n as double) as expected,
log2((a + 0.5) / (expected + 0.5)) as ic,
ic - 3.3 * pow((a + 0.5), (-0.5)) - 2 * pow((a + 0.5), (-1.5)) as ic025,
```

## Design decisions

- **Four groupings plus arithmetic:** the whole table comes from four aggregations and subtraction, with no pair-by-pair self-joins.
- **`count(distinct primaryid)`:** it counts patient cases, not rows, so a case listing the same drug at several doses counts once.
- **Lawyer-reported cases computed alongside:** the `filter (where not is_lw)` columns produce a sensitivity version without lawyer-reported cases in the same scan, so the site can show when a signal depends on litigation reports.
- **Primary-suspect drugs only:** the upstream `int_drug_reaction_pairs` counts only the drug the reporter named as the primary suspect, so concomitant medications don't inflate the counts.
