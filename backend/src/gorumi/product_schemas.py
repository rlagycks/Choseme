from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProductInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PetName(ProductInput):
    name: str = Field(min_length=1, max_length=20)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("이름에는 줄바꿈이나 제어 문자를 사용할 수 없어요.")
        return value


class CreatePet(PetName):
    temperament: Literal["calm", "curious", "practical"]
    answers: dict[str, str] = Field(default_factory=dict, max_length=5)
    age_confirmed: bool = True
    shared_training_consent: bool = False

    @field_validator("age_confirmed")
    @classmethod
    def must_be_confirmed(cls, value):
        if not value:
            raise ValueError("만 14세 이상만 이용할 수 있어요.")
        return value


class InitialAnswerInput(ProductInput):
    option_id: str | None = Field(default=None, min_length=1, max_length=40)


class ReactionInput(ProductInput):
    kind: Literal["rating", "answer"]
    value: str | None = Field(default=None, min_length=1, max_length=500)
    confirm_late: bool = False


class ValueInput(ProductInput):
    value: str | None = Field(default=None, min_length=1, max_length=500)


class LearningInput(ProductInput):
    included: bool


class ConsentInput(ProductInput):
    shared_training_consent: bool


class TasteCorrectionInput(ProductInput):
    key: str = Field(min_length=3, max_length=120, pattern=r"^(tag|name):.+$")
    label: str = Field(min_length=1, max_length=200)
