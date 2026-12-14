-- Run once per firm database as the Neon project owner. Passwords come from the firm's secret store.
create role rr_owner     login nosuperuser nobypassrls nocreaterole nocreatedb password :'owner_pw';
create role rr_publisher login nosuperuser nobypassrls nocreaterole nocreatedb password :'publisher_pw';
create role rr_app       login nosuperuser nobypassrls nocreaterole nocreatedb password :'app_pw';
