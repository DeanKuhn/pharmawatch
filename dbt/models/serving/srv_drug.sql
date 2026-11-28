with signal_counts as (

  select
    identity_key,
    count(*) as n_signals

  from {{ ref('srv_signals') }}

  where ic025 > 0

  group by identity_key

),

final as (

  select
    d.*, 
    coalesce(s.n_signals, 0) as n_signals

  from {{ ref('dim_drug') }} d

  left join signal_counts s
    on s.identity_key = d.identity_key

)

select * from final
