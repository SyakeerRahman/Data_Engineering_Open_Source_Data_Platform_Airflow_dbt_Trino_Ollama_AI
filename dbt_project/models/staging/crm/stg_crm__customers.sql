-- Staging model: CRM Customers
-- Source: source_crm.customers (PostgreSQL → Airbyte → S3 → Glue)
-- Locally: source_crm.customers (PostgreSQL seed data)
-- One row per customer. Master customer reference for all joins.

with source as (
    select * from {{ source('crm', 'customers') }}
),

renamed as (
    select
        customer_id,
        customer_name,
        customer_segment,
        lower(trim(email))                          as email,
        phone,
        state,
        country,
        coalesce(revenue_myr, 0)                    as revenue_myr,
        cast(created_at as timestamp)               as created_at,
        cast(updated_at as timestamp)               as updated_at,

        -- Metadata
        current_timestamp                           as _loaded_at

    from source
    where customer_id is not null
)

select * from renamed
