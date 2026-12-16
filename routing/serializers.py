from rest_framework import serializers


class OptimizeTripSerializer(serializers.Serializer):
    start = serializers.JSONField(help_text="US address string or {lat, lon} object.")
    finish = serializers.JSONField()
    initial_fuel_gallons = serializers.JSONField(required=False)
    initial_fuel_price_per_gallon = serializers.JSONField(required=False)
    reserve = serializers.JSONField(required=False)
    corridor_miles = serializers.JSONField(required=False)