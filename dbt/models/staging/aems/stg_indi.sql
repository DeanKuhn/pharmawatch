with indi as (

	select * from {{ source('faers', 'indi') }}

),

final as (
	
	select
		primaryid,
		caseid,
    -- add indi columns

	from indi

)

select * from final
