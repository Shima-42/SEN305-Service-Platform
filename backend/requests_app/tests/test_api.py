from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from requests_app.models import Category, Comment, ServiceRequest


class ServiceRequestApiTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user("owner", password="pass12345")
        self.other = User.objects.create_user("other", password="pass12345")
        self.staff = User.objects.create_user(
            "staff", password="pass12345", is_staff=True
        )
        self.category = Category.objects.create(name="ICT Support", is_active=True)
        self.item = ServiceRequest.objects.create(
            requester=self.owner,
            category=self.category,
            title="Laboratory computer cannot start",
            description="The workstation has no power indication.",
            location="Software Laboratory",
            priority="HIGH",
        )
        self.list_url = reverse("service-request-list")
        self.detail_url = reverse("service-request-detail", args=[self.item.id])

    def test_anonymous_user_cannot_list_requests(self):
        response = self.client.get(self.list_url)
        self.assertIn(
            response.status_code,
            {status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN},
        )

    def test_owner_can_retrieve_request(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.detail_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], str(self.item.id))

    def test_other_requester_receives_not_found(self):
        self.client.force_authenticate(self.other)
        response = self.client.get(self.detail_url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_create_ignores_server_owned_fields(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            self.list_url,
            {
                "category": self.category.id,
                "title": "Projector loses signal repeatedly",
                "description": "HDMI signal disappears after ten minutes.",
                "location": "Room B12",
                "priority": "MEDIUM",
                "requester": self.other.id,
                "status": "RESOLVED",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created = ServiceRequest.objects.get(id=response.data["id"])
        self.assertEqual(created.requester, self.owner)
        self.assertEqual(created.status, ServiceRequest.Status.OPEN)

    def test_owner_can_add_comment(self):
        self.client.force_authenticate(self.owner)
        url = reverse("service-request-add-comment", args=[self.item.id])
        response = self.client.post(url, {"body": "Cable checked."}, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        comment = Comment.objects.get(service_request=self.item)
        self.assertEqual(comment.author, self.owner)

    def test_list_contains_only_current_user_items(self):
        ServiceRequest.objects.create(
            requester=self.other,
            category=self.category,
            title="Other user request record",
            description="This record must not appear for the owner.",
            location="Room C10",
            priority="LOW",
        )
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.list_url)
        returned_ids = {row["id"] for row in response.data["results"]}
        self.assertIn(str(self.item.id), returned_ids)
        self.assertEqual(len(returned_ids), 1)

    def test_status_filter(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.list_url, {"status": "OPEN"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            all(row["status"] == "OPEN" for row in response.data["results"])
        )

    def test_categories_list_returns_active_ordered_by_name(self):
        Category.objects.create(name="Facilities", is_active=True)
        Category.objects.create(name="Archived Dept", is_active=False)
        self.client.force_authenticate(self.owner)

        response = self.client.get(reverse("category-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [row["name"] for row in response.data["results"]]
        self.assertEqual(names, ["Facilities", "ICT Support"])

    def test_categories_post_not_allowed(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            reverse("category-list"), {"name": "New Category"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED) 

    def test_summary_differs_between_requester_and_staff(self):
        ServiceRequest.objects.create(
            requester=self.other,
            category=self.category,
            title="Lab air conditioner leaking",
            description="Water dripping near power outlet.",
            location="Room A04",
            priority="MEDIUM",
            status=ServiceRequest.Status.ASSIGNED,
        )

        self.client.force_authenticate(self.owner)
        owner_resp = self.client.get(reverse("service-request-summary"))
        self.assertEqual(owner_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(
            owner_resp.data,
            {
                "total": 1,
                "open": 1,
                "assigned": 0,
                "in_progress": 0,
                "resolved": 0,
                "closed": 0,
            },
        )

        self.client.force_authenticate(self.staff)
        staff_resp = self.client.get(reverse("service-request-summary"))
        self.assertEqual(staff_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(
            staff_resp.data,
            {
                "total": 2,
                "open": 1,
                "assigned": 1,
                "in_progress": 0,
                "resolved": 0,
                "closed": 0,
            },
        )  

    def test_staff_can_add_internal_comment_hidden_from_requester(self):
        url = reverse("service-request-internal-comments", args=[self.item.id])

        self.client.force_authenticate(self.owner)
        denied = self.client.post(
            url, {"body": "Requester should not post internal note."}, format="json"
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.staff)
        created_resp = self.client.post(
            url, {"body": "Escalated to hardware vendor."}, format="json"
        )
        self.assertEqual(created_resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(created_resp.data["is_internal"])
        self.assertEqual(created_resp.data["author"]["username"], "staff")

        # Staff sees internal comment on detail view
        staff_detail = self.client.get(self.detail_url)
        self.assertEqual(len(staff_detail.data["comments"]), 1)

        # Owner does not see internal comment on detail view
        self.client.force_authenticate(self.owner)
        owner_detail = self.client.get(self.detail_url)
        self.assertEqual(owner_detail.data["comments"], [])