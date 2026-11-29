from pydantic import BaseModel, EmailStr, Field


class UserRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=100)


class UserLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=100)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class SessionResponse(BaseModel):
    message: str
    csrf_token: str


class RegistrationResponse(BaseModel):
    message: str


class UserResponse(BaseModel):
    id: str
    email: EmailStr
    role: str
    is_active: bool
    email_verified: bool
    email_verification_required: bool

    class Config:
        from_attributes = True


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=100)
    new_password: str = Field(..., min_length=8, max_length=100)


class DeleteAccountConfirmRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=100)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class EmailVerificationRequest(BaseModel):
    email: EmailStr


class ConfirmEmailRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    new_password: str = Field(..., min_length=8, max_length=100)


class GoogleChallengeRequest(BaseModel):
    binding_hash: str = Field(..., pattern=r"^[a-f0-9]{64}$")


class GoogleLoginRequest(BaseModel):
    credential: str = Field(..., min_length=1, max_length=12000)
    nonce: str = Field(..., min_length=20, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    verifier: str = Field(..., min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    existing_password: str | None = Field(default=None, min_length=1, max_length=100)
