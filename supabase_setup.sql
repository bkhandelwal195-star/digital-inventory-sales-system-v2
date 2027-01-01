-- SmartShop Manager v2 cloud storage setup.
-- Run this once in Supabase Dashboard -> SQL Editor.
-- Keep SUPABASE_SERVICE_ROLE_KEY only in Streamlit server-side Secrets.

create table if not exists public.smartshop_state (
    id integer primary key check (id = 1),
    data jsonb not null,
    revision bigint not null default 0,
    updated_at timestamptz not null default now()
);

alter table public.smartshop_state
    add column if not exists revision bigint not null default 0;

alter table public.smartshop_state enable row level security;

-- Compare-and-save: prevents a stale browser session from overwriting newer data.
create or replace function public.smartshop_save_state(
    p_data jsonb,
    p_expected_revision bigint
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
declare
    new_revision bigint;
    current_revision bigint;
begin
    if jsonb_typeof(p_data) <> 'object'
       or jsonb_typeof(coalesce(p_data->'shops', '{}'::jsonb)) <> 'object'
       or jsonb_typeof(coalesce(p_data->'users', '{}'::jsonb)) <> 'object' then
        return jsonb_build_object('saved', false, 'message', 'Invalid SmartShop data.');
    end if;

    if p_expected_revision = 0 then
        insert into public.smartshop_state (id, data, revision, updated_at)
        values (1, p_data, 1, now())
        on conflict (id) do nothing;
        if found then
            return jsonb_build_object('saved', true, 'revision', 1);
        end if;
    end if;

    update public.smartshop_state
       set data = p_data,
           revision = revision + 1,
           updated_at = now()
     where id = 1 and revision = p_expected_revision
     returning revision into new_revision;

    if new_revision is null then
        select revision into current_revision
          from public.smartshop_state where id = 1;
        return jsonb_build_object('saved', false, 'current_revision', current_revision,
                                  'message', 'Data changed in another session. Refresh and retry.');
    end if;
    return jsonb_build_object('saved', true, 'revision', new_revision);
end;
$$;

-- Atomic sale: locks the JSON document, checks current stock, deducts all quantities,
-- updates sold counts, and appends the bill in the same database transaction.
create or replace function public.smartshop_commit_sale(
    p_shop_id text,
    p_bill jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = pg_catalog, public
as $$
declare
    current_data jsonb;
    shop_record jsonb;
    products jsonb;
    updated_products jsonb := '[]'::jsonb;
    item_record jsonb;
    product_record jsonb;
    product_id text;
    current_price numeric;
    billed_price numeric;
    qty integer;
    required_qty integer;
    available_qty integer;
    purchase_price numeric;
    sale_price numeric;
    profit_total numeric := 0;
    profit_cost_review boolean := false;
    calculated_total numeric := 0;
    bill_total numeric;
    new_bill jsonb;
    new_revision bigint;
    shops_obj jsonb;
    users_obj jsonb;
begin
    if coalesce(jsonb_typeof(p_bill), '') <> 'object'
       or coalesce(jsonb_typeof(p_bill->'items'), '') <> 'array'
       or jsonb_array_length(coalesce(p_bill->'items', '[]'::jsonb)) = 0 then
        return jsonb_build_object('saved', false, 'message', 'Bill has no valid items.');
    end if;
    if coalesce(trim(p_shop_id), '') = '' or coalesce(trim(p_bill->>'bill_id'), '') = '' then
        return jsonb_build_object('saved', false, 'message', 'Shop ID and bill ID are required.');
    end if;

    select data into current_data
      from public.smartshop_state where id = 1 for update;
    if current_data is null then
        return jsonb_build_object('saved', false, 'message', 'Cloud shop data is not initialized.');
    end if;

    shop_record := coalesce(current_data->'shops'->p_shop_id, current_data->'users'->p_shop_id);
    if shop_record is null or jsonb_typeof(shop_record) <> 'object' then
        return jsonb_build_object('saved', false, 'message', 'Shop record was not found.');
    end if;
    products := coalesce(shop_record->'products', '[]'::jsonb);
    if coalesce(jsonb_typeof(products), '') <> 'array'
       or coalesce(jsonb_typeof(shop_record->'bills'), 'array') <> 'array' then
        return jsonb_build_object('saved', false, 'message', 'Shop product or bill data is invalid.');
    end if;

    -- Idempotency: a retry using the same bill ID returns the existing bill.
    select value into new_bill
      from jsonb_array_elements(coalesce(shop_record->'bills', '[]'::jsonb))
     where value->>'bill_id' = p_bill->>'bill_id'
     limit 1;
    if new_bill is not null then
        return jsonb_build_object('saved', true, 'bill', new_bill, 'message', 'Bill was already recorded.');
    end if;

    -- Validate every requested product and aggregate duplicate lines.
    for item_record in select value from jsonb_array_elements(p_bill->'items') loop
        product_id := coalesce(item_record->>'id', '');
        if coalesce(item_record->>'qty', '') !~ '^[0-9]+$' then
            return jsonb_build_object('saved', false, 'message', 'Invalid quantity in bill.');
        end if;
        qty := (item_record->>'qty')::integer;
        if product_id = '' or qty <= 0 then
            return jsonb_build_object('saved', false, 'message', 'Invalid product or quantity in bill.');
        end if;
        select value into product_record from jsonb_array_elements(products)
         where value->>'id' = product_id limit 1;
        if product_record is null then
            return jsonb_build_object('saved', false, 'message', 'A billed product no longer exists.');
        end if;
        if coalesce(product_record->>'sell_price', '') !~ '^[0-9]+(\.[0-9]+)?$'
           or coalesce(item_record->>'sell_price', '') !~ '^[0-9]+(\.[0-9]+)?$' then
            return jsonb_build_object('saved', false, 'message', 'Invalid selling price in product or bill.');
        end if;
        current_price := (product_record->>'sell_price')::numeric;
        billed_price := (item_record->>'sell_price')::numeric;
        if abs(current_price - billed_price) > 0.0001 then
            return jsonb_build_object('saved', false,
                'message', 'Selling price changed in another session. Refresh the cart and try again.');
        end if;
        calculated_total := calculated_total + (billed_price * qty);
    end loop;
    if coalesce(p_bill->>'total', '') !~ '^[0-9]+(\.[0-9]+)?$' then
        return jsonb_build_object('saved', false, 'message', 'Invalid bill total.');
    end if;
    bill_total := (p_bill->>'total')::numeric;
    if abs(bill_total - calculated_total) > 0.02 then
        return jsonb_build_object('saved', false, 'message', 'Bill total does not match item prices and quantities.');
    end if;

    for product_record in select value from jsonb_array_elements(products) loop
        product_id := product_record->>'id';
        select coalesce(sum((value->>'qty')::integer), 0)
          into required_qty
          from jsonb_array_elements(p_bill->'items')
         where value->>'id' = product_id;
        if required_qty > 0 then
            if coalesce(product_record->>'stock', '') !~ '^[0-9]+$'
               or coalesce(product_record->>'buy_price', '0') !~ '^[0-9]+(\.[0-9]+)?$'
               or coalesce(product_record->>'sold_qty', '0') !~ '^[0-9]+$' then
                return jsonb_build_object('saved', false, 'message', 'Product has invalid stock or purchase-cost data.');
            end if;
            available_qty := (product_record->>'stock')::integer;
            if available_qty < required_qty then
                return jsonb_build_object('saved', false,
                    'message', 'Insufficient stock for ' || coalesce(product_record->>'name', product_id) ||
                               '. Available: ' || available_qty || ', requested: ' || required_qty || '.');
            end if;
            purchase_price := coalesce(nullif(product_record->>'buy_price', '')::numeric, 0);
            select coalesce(sum(((value->>'sell_price')::numeric - purchase_price) * (value->>'qty')::integer), 0)
              into sale_price
              from jsonb_array_elements(p_bill->'items') where value->>'id' = product_id;
            if coalesce(product_record->'needs_cost_review', 'false'::jsonb) = 'true'::jsonb
               or (purchase_price <= 0 and current_price > 0) then
                profit_cost_review := true;
            else
                profit_total := profit_total + sale_price;
            end if;
            product_record := jsonb_set(product_record, '{stock}', to_jsonb(available_qty - required_qty), true);
            product_record := jsonb_set(product_record, '{sold_qty}',
                to_jsonb(coalesce((product_record->>'sold_qty')::integer, 0) + required_qty), true);
        end if;
        updated_products := updated_products || jsonb_build_array(product_record);
    end loop;

    new_bill := jsonb_set(p_bill, '{profit}', to_jsonb(round(profit_total, 2)), true);
    new_bill := jsonb_set(new_bill, '{profit_cost_review}', to_jsonb(profit_cost_review), true);
    shop_record := jsonb_set(shop_record, '{products}', updated_products, true);
    shop_record := jsonb_set(shop_record, '{bills}',
        coalesce(shop_record->'bills', '[]'::jsonb) || jsonb_build_array(new_bill), true);

    shops_obj := jsonb_set(coalesce(current_data->'shops', '{}'::jsonb), array[p_shop_id], shop_record, true);
    users_obj := jsonb_set(coalesce(current_data->'users', '{}'::jsonb), array[p_shop_id], shop_record, true);
    current_data := jsonb_set(current_data, '{shops}', shops_obj, true);
    current_data := jsonb_set(current_data, '{users}', users_obj, true);

    update public.smartshop_state
       set data = current_data,
           revision = revision + 1,
           updated_at = now()
     where id = 1 returning revision into new_revision;

    return jsonb_build_object('saved', true, 'revision', new_revision, 'bill', new_bill);
end;
$$;

-- Do not create anon/authenticated policies. The Streamlit server uses its private service key.
revoke all on function public.smartshop_save_state(jsonb, bigint) from public, anon, authenticated;
revoke all on function public.smartshop_commit_sale(text, jsonb) from public, anon, authenticated;
grant execute on function public.smartshop_save_state(jsonb, bigint) to service_role;
grant execute on function public.smartshop_commit_sale(text, jsonb) to service_role;
