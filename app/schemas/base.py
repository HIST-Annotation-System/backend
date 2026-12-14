from pydantic import BaseModel, ConfigDict


class Schema(BaseModel):
    # A response always carries every field, defaults included: the OpenAPI schema says so, and the generated frontend
    # types don't make them optional.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
