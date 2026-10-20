# MindMitra 3-class sensor dataset (SYNTHETIC)

## File
`mindmitra_sensor_3class_synthetic.csv`

## Columns
`time_ms, ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude, label`

The first 11 columns follow the user's ESP32 MindMitra sensor CSV format. `label` is the added target column.

## Classes
- `NORMAL`
- `MEDIUM`
- `NOT_NORMAL`

## Size
6,000 rows total; 2,000 generated rows per class.

## Important limitations
- Every row is synthetically generated. It is NOT the user's measured sensor data.
- Labels were assigned from generated scenarios, not from validated human self-reports or expert annotations.
- These classes do not diagnose stress or any medical/psychological condition.
- Do not use this dataset to claim real-world model accuracy. It is suitable for testing the CSV pipeline, preprocessing, training code, and app integration only.
- Real readings may use different units, scales, sensor orientations, and missing-value patterns. Validate sensor ranges and signal quality before training on hardware data.
- The synthetic values are not intended to reproduce the precise calibration of the MAX30102, GSR circuit, or MPU6050.
