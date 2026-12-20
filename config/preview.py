from django.middleware.security import SecurityMiddleware


class PreviewSecurityMiddleware(SecurityMiddleware):
    def process_request(self, request):
        # Only the loopback-bound Docker preview uses HTTP.
        if request.get_host() == "localhost:18000":
            return None
        return super().process_request(request)
