from django.contrib.auth.models import Group
from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth import authenticate
from account.models import CustomUser, UserName
from django.utils.crypto import get_random_string


def _demote_other_primary_names(instance: UserName) -> None:
    """Keep at most one primary name per user."""
    if instance.is_primary:
        UserName.objects.filter(user=instance.user, is_primary=True).exclude(
            pk=instance.pk
        ).update(is_primary=False)


class UserNameSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserName
        fields = [
            "id",
            "language",
            "type",
            "text",
            "is_primary",
        ]

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        _demote_other_primary_names(instance)
        return instance


class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True, required=True, validators=[validate_password]
    )
    password2 = serializers.CharField(write_only=True, required=True)
    names = UserNameSerializer(read_only=True, many=True)

    class Meta:
        model = CustomUser
        fields = (
            "id",
            "username",
            "password",
            "password2",
            "email",
            "display_name",
            "birth_date",
            "death_date",
            "is_dead",
            "names",
        )
        extra_kwargs = {
            "display_name": {"required": False},
            "email": {"required": True},
            "username": {"read_only": False},
        }

    def validate(self, attrs):
        password = attrs.get("password")
        password2 = attrs.get("password2")
        if password is None and password2 is None:
            return attrs
        if password != password2:
            raise serializers.ValidationError(
                {"password": "Password fields didn't match."}
            )
        return attrs

    def create(self, validated_data):
        digits = 6
        validated_data.pop("password2")

        if validated_data.get("username"):
            return CustomUser.objects.create_user(**validated_data)

        while True:
            username = "u" + get_random_string(digits, "0123456789")
            if not CustomUser.objects.filter(username=username).exists():
                validated_data["username"] = username
                return CustomUser.objects.create_user(**validated_data)
            digits += 1

    def update(self, instance, validated_data):
        validated_data.pop("password2", None)
        password = validated_data.pop("password", None)
        instance = super().update(instance, validated_data)
        if password:
            instance.set_password(password)
            instance.save(update_fields=["password"])
        return instance


class GroupSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Group
        fields = ["url", "name"]


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(
        style={"input_type": "password"}, trim_whitespace=False
    )

    def validate(self, attrs):
        username = attrs.get("username")
        password = attrs.get("password")

        if username and password:
            user = authenticate(
                request=self.context.get("request"),
                username=username,
                password=password,
            )
            if not user:
                msg = "Unable to log in with provided credentials."
                raise serializers.ValidationError(msg, code="authorization")
        else:
            msg = 'Must include "username" and "password".'
            raise serializers.ValidationError(msg, code="authorization")

        attrs["user"] = user
        return attrs


class ProfileSerializer(UserSerializer):
    class Meta(UserSerializer.Meta):
        fields = [
            "id",
            "username",
            "email",
            "display_name",
            "birth_date",
            "death_date",
            "is_dead",
        ]
        extra_kwargs = {
            "username": {"required": False},
            "display_name": {"required": False},
            "password": {"required": False},
            "password2": {"required": False},
            "email": {"required": False},
            "birth_date": {"required": False},
            "death_date": {"required": False},
            "is_dead": {"required": False},
        }

    # Don't include email, if request.user is not the user itself
    def to_representation(self, instance):
        representation = super().to_representation(instance)
        req_user = self.context["request"].user
        id = instance.id
        if id and id != req_user.id:
            representation.pop("email")
        return representation

    # overwrite password check
    def validate(self, args):
        return args


class UserNameCreateSerializer(UserNameSerializer):
    class Meta:
        model = UserName
        fields = [
            "id",
            "language",
            "type",
            "text",
            "is_primary",
        ]

    def create(self, validated_data):
        validated_data["user"] = self.context["user"]
        instance = super().create(validated_data)
        _demote_other_primary_names(instance)
        return instance
