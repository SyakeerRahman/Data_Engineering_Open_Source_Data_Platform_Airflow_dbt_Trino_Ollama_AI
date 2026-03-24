-- Staging model: Finance Transactions
-- Source: source_finance.transactions
-- One row per financial transaction (payment, refund, adjustment).
-- Amounts always in MYR.

with source as (
    select * from {{ source('finance', 'transactions') }}
),

renamed as (
    select
        trx_id,
        customer_id,
        invoice_id,
        trx_type,
        amount_myr,
        currency,
        payment_method,
        status,
        cast(trx_date as date)                      as trx_date,
        cast(created_at as timestamp)               as created_at,

        -- Derived
        case when trx_type = 'refund' then -1 else 1 end
            * amount_myr                            as net_amount_myr,
        extract(year from trx_date)                 as trx_year,
        extract(month from trx_date)                as trx_month,

        -- Metadata
        current_timestamp                           as _loaded_at

    from source
    where trx_id is not null
)

select * from renamed
