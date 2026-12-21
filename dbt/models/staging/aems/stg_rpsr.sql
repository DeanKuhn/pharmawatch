with rpsr as (

	select * from {{source('faers', 'rpsr') }}

),

final as (

	select
		primaryid,
		caseid,
    -- rsrp column(s)
	
	from rpsr

)

select * from final
