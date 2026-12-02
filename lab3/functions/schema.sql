CREATE TABLE IF NOT EXISTS measurements (
    sensor_id   varchar(128)         NOT NULL,
    sensor_type varchar(16)          NOT NULL,
    measured_at timestamp with time zone NOT NULL,
    value       double precision     NOT NULL,
    unit        varchar(16)          NOT NULL,
    latitude    double precision     NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude   double precision     NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    is_anomaly  boolean              NOT NULL,
    object_key  text,
    PRIMARY KEY (sensor_id, measured_at),
    CHECK (sensor_type IN ('temperature', 'humidity', 'illuminance', 'camera')),
    CHECK ((sensor_type = 'camera') = (object_key IS NOT NULL))
)
