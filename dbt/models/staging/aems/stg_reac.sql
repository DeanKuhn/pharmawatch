with reac as (

	select * from {{source('faers', 'reac') }}

),

final as (

	select
		primaryid,
		caseid,
		upper(trim(pt)) as reaction_pt
	
	from reac

)

select * from final
