-- Neutralize Kornte Engine local runtime license & trial cache on staging clones.
-- Clears production key binding so non-production clones never trigger revocation alerts.

UPDATE kornte_local_license
   SET environment = 'staging',
       lease_token = NULL,
       validation_state = 'unconfigured',
       seat_policy_bound = false,
       in_offline_grace = false,
       offline_grace_until = NULL,
       lease_expires_at = NULL,
       last_error = 'Neutralized for non-production staging environment';

INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date)
VALUES ('kornte.license.role', 'client', 1, 1, NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC')
ON CONFLICT (key) DO UPDATE SET value = 'client', write_date = NOW() AT TIME ZONE 'UTC';
