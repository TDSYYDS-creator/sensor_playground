def decide(context):
    temperature = context["observation"]["air_temperature"]
    if temperature > context["parameters"]["target"]:
        return {"T_set": 21, "fan_level": "High", "ac_on": True, "ac_mode": "cool"}
    return {"T_set": 26, "fan_level": "Low", "ac_on": True, "ac_mode": "cool"}
