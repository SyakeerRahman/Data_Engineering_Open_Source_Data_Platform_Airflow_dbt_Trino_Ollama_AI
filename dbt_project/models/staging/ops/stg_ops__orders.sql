-- Staging model: Ops Orders
-- Source: source_ops.orders
-- One row per customer order.

with source as (
    select * from {{ source('ops', 'orders') }}
),

renamed as (
    select
        order_id,
        customer_id,
        product_id,
        quantity,
        unit_price_myr,
        total_myr,
        status,
        region,
        cast(order_date as date)                    as order_date,
        cast(delivered_date as date)                as delivered_date,
        cast(created_at as timestamp)               as created_at,

        -- Derived
        case
            when delivered_date is not null
            then delivered_date - order_date
        end                                         as days_to_deliver,

        extract(year from order_date)               as order_year,
        extract(month from order_date)              as order_month,

        -- Metadata
        current_timestamp                           as _loaded_at

    from source
    where order_id is not null
)

select * from renamed
