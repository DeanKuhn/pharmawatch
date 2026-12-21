with outc as (

	select * from {{ source('faers', 'outc') }}

),

final as (
	
	select
		primaryid,
		caseid,
		coalesce(outc_cod, outc_code) as outcome_code

	from outc

)

select * from final
