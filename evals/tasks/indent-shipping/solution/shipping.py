"""Shipping prices."""


class Shipping:
    def __init__(self, base=5.0, per_kg=1.5):
        self.base = base
        self.per_kg = per_kg

    def cost(self, weight, express=False):
        """Price in dollars for a parcel of `weight` kg."""
        if weight <= 0:
            raise ValueError("weight must be positive")
        if express:
            if weight < 1:
                return 15.0
            return 15.0 + 4.0 * weight
        else:
            if weight > 20:
                return 40.0
            if weight < 1:
                return self.base
            return self.base + self.per_kg * weight
