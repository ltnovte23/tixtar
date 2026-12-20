from allauth.account.forms import SignupForm as AllauthSignupForm


class SignupForm(AllauthSignupForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "password1" in self.fields:
            self.fields["password1"].help_text = (
                "至少 8 個字元，不必混合大小寫或符號。可用長句，請避開常見密碼、帳號和電子信箱。"
            )
